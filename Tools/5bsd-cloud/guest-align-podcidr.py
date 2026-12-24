#!/usr/bin/env python3.12
"""Align an idle disposable worker to its API-observed IPv4 PodCIDR.

Run inside the guest as root, with kubelet stopped. This changes only the
matching-lab CNI bridge and adds a route to one peer's pod subnet. The API
assignment must be obtained independently from the Node object.
"""
import argparse
import ipaddress
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile

ROOT = Path('/')
CONFIG = Path('/usr/local/etc/cni/net.d/10-matching.conflist')
RC = Path('/etc/rc.conf')
LEASES = Path('/var/run/cni/networks/matching-lab')
STATE = Path('/root/5bsd-podcidr-alignment')
CRI = ['crictl', '--runtime-endpoint', 'unix:///var/run/crio/crio.sock', '--timeout', '120s']


def net(value):
    return ipaddress.IPv4Network(value, strict=True)


def validate(cluster, assigned, peer_subnet, peer_link, peer):
    cluster, assigned, peer_subnet, peer_link = map(net, (cluster, assigned, peer_subnet, peer_link))
    peer = ipaddress.IPv4Address(peer)
    if (not cluster.is_private or not assigned.subnet_of(cluster) or
        not peer_subnet.subnet_of(cluster) or assigned.prefixlen != 24 or
        peer_subnet.prefixlen != 24 or assigned.overlaps(peer_subnet) or
        cluster.overlaps(peer_link) or not peer_link.is_private or
        peer not in peer_link or peer in (peer_link.network_address, peer_link.broadcast_address)):
        raise ValueError('require distinct cluster /24 pod subnets and a private, disjoint peer link with a usable peer address')
    return cluster, assigned, peer_subnet, peer_link, peer


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def atomic(path, contents, mode):
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(contents)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def ipv4_interfaces(text):
    """Parse ifconfig output, rejecting unrecognized IPv4 address lines."""
    result = []
    interface = None
    for line in text.splitlines():
        if line and not line[0].isspace():
            interface = line.split(':', 1)[0]
        if re.match(r'^\s*inet\s', line):
            match = re.match(r'^\s*inet\s+(\d+\.\d+\.\d+\.\d+)\s+netmask\s+(0x[0-9a-fA-F]+|\d+\.\d+\.\d+\.\d+)(?:\s|$)', line)
            if not interface or not match:
                raise RuntimeError('unrecognized ifconfig IPv4 output')
            mask = match.group(2)
            if mask.startswith('0x'):
                mask = str(ipaddress.IPv4Address(int(mask, 16)))
            address = ipaddress.IPv4Address(match.group(1))
            network = ipaddress.IPv4Network(str(address) + '/' + mask, strict=False)
            result.append((interface, address, network))
    return result


def check_bridge(text, subnet):
    # ifconfig cni-match output may be supplied alone or within ifconfig -a.
    entries = ipv4_interfaces(text)
    if 'member:' in text or entries != [('cni-match', subnet.network_address + 1, subnet)]:
        raise RuntimeError('bridge has members, unexpected IPv4 addresses, or incorrect netmask')


def has_bridge(text):
    return any(line.startswith('cni-match:') for line in text.splitlines())


def route_fields(text):
    return dict(line.strip().split(':', 1) for line in text.splitlines() if ':' in line)


def align(cluster, assigned, peer_subnet, peer_link, peer):
    cluster, assigned, peer_subnet, peer_link, peer = validate(cluster, assigned, peer_subnet, peer_link, peer)
    if os.geteuid() != 0 or not (ROOT / 'tests/5bsd-cloud-disposable').is_file():
        raise RuntimeError('root and disposable guest marker required')
    if run('sysctl', '-n', 'kern.mac_capability_isolation.enforce') != '1':
        raise RuntimeError('enforcing guest required')
    # service status uses a nonzero exit for a stopped service.
    if subprocess.run(['service', 'kubelet', 'onestatus'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        raise RuntimeError('stop kubelet before alignment')
    # A stopped service or stale pidfile is insufficient: detect an unmanaged
    # process too, and reject pgrep errors rather than treating them as absence.
    if subprocess.run(['pgrep', '-x', 'kubelet'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 1:
        raise RuntimeError('kubelet process exists or process inventory failed')
    if run(*CRI, 'pods', '-q') or run(*CRI, 'ps', '-a', '-q') or run('jls', '-h', 'jid') != 'jid':
        raise RuntimeError('empty CRI and jail inventory required')
    before = CONFIG.read_bytes()
    rc_before = RC.read_bytes()
    rc_mode = RC.stat().st_mode & 0o7777
    config_mode = CONFIG.stat().st_mode & 0o7777
    config = json.loads(before)
    bridge = config['plugins'][0]
    ipam = bridge['ipam']
    if config['name'] != 'matching-lab' or bridge['type'] != 'bridge' or bridge['bridge'] != 'cni-match' or ipam['type'] != 'host-local':
        raise RuntimeError('unexpected CNI configuration')
    ranges = ipam['ranges']
    if len(ranges) != 1 or len(ranges[0]) != 1:
        raise RuntimeError('one host-local range required')
    old = net(ranges[0][0]['subnet'])
    if old.prefixlen != 24 or not old.is_private or old.overlaps(peer_subnet) or old.overlaps(peer_link) or old == assigned:
        raise RuntimeError('old subnet must be a different private /24 disjoint from peer and link')
    if ranges[0][0].get('gateway') != str(old.network_address + 1):
        raise RuntimeError('unexpected old gateway')
    all_interfaces = run('ifconfig', '-a')
    bridge_present = has_bridge(all_interfaces)
    output = run('ifconfig', 'cni-match') if bridge_present else ''
    if bridge_present:
        check_bridge(output, old)
    for name, address, network in ipv4_interfaces(all_interfaces):
        if name != 'cni-match' and network.overlaps(assigned):
            raise RuntimeError('assigned pod subnet overlaps interface ' + name + ': ' + str(network))
    if LEASES.is_symlink() or (LEASES.exists() and not LEASES.is_dir()):
        raise RuntimeError('unexpected CNI lease directory')
    for item in LEASES.iterdir() if LEASES.exists() else ():
        try:
            ipaddress.ip_address(item.name)
        except ValueError:
            continue
        raise RuntimeError('IP lease remains: ' + item.name)
    # A routed peer makes adding a route via that peer unreliable or recursive.
    route = run('route', '-n', 'get', str(peer))
    lines = route_fields(route)
    interface = lines.get('interface', '').strip()
    gateway = lines.get('gateway', '').strip()
    if not interface or (gateway and not gateway.startswith('link#')):
        raise RuntimeError('peer must have a direct interface route')
    interface_text = run('ifconfig', interface)
    addresses = re.findall(r'\binet\s+(\d+\.\d+\.\d+\.\d+)', interface_text)
    if not any(ipaddress.IPv4Address(address) in peer_link for address in addresses):
        raise RuntimeError('peer link does not match route interface address')
    # Avoid modifying or taking ownership of existing persistent configuration.
    if b'5bsd_cp_pods' in rc_before:
        raise RuntimeError('persistent route name already exists')
    STATE.mkdir(mode=0o700)  # Existing state must be examined, not overwritten.
    (STATE / 'conflist.before').write_bytes(before)
    (STATE / 'rc.conf.before').write_bytes(rc_before)
    (STATE / 'bridge.before').write_text(output + '\n' if bridge_present else 'ABSENT\n')
    report = {'result': 'RUNNING', 'assigned_pod_cidr': str(assigned), 'peer_pod_cidr': str(peer_subnet), 'peer': str(peer), 'scope': 'Configuration only; API assignment supplied by operator; no traffic or readiness test'}
    def save():
        atomic(STATE / 'result.json', (json.dumps(report, indent=2) + '\n').encode(), 0o600)
    save()
    old_removed = new_added = route_added = config_changed = rc_changed = False
    try:
        if bridge_present:
            run('ifconfig', 'cni-match', 'inet', str(old.network_address + 1), '-alias')
            old_removed = True
            run('ifconfig', 'cni-match', 'inet', str(assigned.network_address + 1) + '/24', 'up')
            new_added = True
        elif has_bridge(run('ifconfig', '-a')):
            raise RuntimeError('bridge appeared during alignment')
        ranges[0][0]['subnet'] = str(assigned)
        ranges[0][0]['gateway'] = str(assigned.network_address + 1)
        atomic(CONFIG, (json.dumps(config, indent=2) + '\n').encode(), config_mode)
        config_changed = True
        run('route', 'add', '-net', str(peer_subnet), str(peer))
        route_added = True
        # sysrc preserves other static route entries; snapshot lets us roll back.
        rc_changed = True
        run('sysrc', 'static_routes+=5bsd_cp_pods', 'route_5bsd_cp_pods=-net ' + str(peer_subnet) + ' ' + str(peer))
        if bridge_present:
            bridge_after = run('ifconfig', 'cni-match')
            check_bridge(bridge_after, assigned)
        else:
            if has_bridge(run('ifconfig', '-a')):
                raise RuntimeError('bridge appeared during alignment')
            bridge_after = 'ABSENT: CNI will create it on sandbox start'
        peer_route = run('route', '-n', 'get', str(peer_subnet.network_address + 1))
        fields = {key: value.strip() for key, value in route_fields(peer_route).items()}
        try:
            actual_route = ipaddress.IPv4Network(fields['destination'] + '/' + fields['mask'], strict=True)
        except (KeyError, ValueError) as exc:
            raise RuntimeError('unrecognized peer route') from exc
        if actual_route != peer_subnet or fields.get('gateway') != str(peer) or fields.get('interface') != interface:
            raise RuntimeError('peer route does not match requested subnet, gateway and interface')
        report.update(result='ALIGNED_NOT_TRAFFIC_TESTED', bridge=bridge_after, peer_route=peer_route)
        save()
        return report
    except Exception as error:
        failures = []
        def undo(label, action):
            try:
                action()
            except Exception as exc:
                failures.append(label + ': ' + str(exc))
        if rc_changed:
            undo('restore rc.conf', lambda: atomic(RC, rc_before, rc_mode))
        if route_added:
            undo('delete route', lambda: run('route', 'delete', '-net', str(peer_subnet), str(peer)))
        if config_changed:
            undo('restore CNI', lambda: atomic(CONFIG, before, config_mode))
        if new_added:
            undo('remove new address', lambda: run('ifconfig', 'cni-match', 'inet', str(assigned.network_address + 1), '-alias'))
        if old_removed:
            undo('restore old address', lambda: run('ifconfig', 'cni-match', 'inet', str(old.network_address + 1) + '/24', 'up'))
        report.update(result='FAILED_ROLLBACK_INCOMPLETE' if failures else 'FAILED_ROLLED_BACK', error=str(error), rollback_errors=failures)
        save()
        raise RuntimeError(json.dumps(report)) from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('cluster-cidr', 'assigned-pod-cidr', 'peer-pod-cidr', 'peer-link-cidr', 'peer-address'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    os.environ['PATH'] = '/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin'
    try:
        print(json.dumps(align(args.cluster_cidr, args.assigned_pod_cidr, args.peer_pod_cidr, args.peer_link_cidr, args.peer_address), indent=2))
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError, KeyError, IndexError, TypeError) as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
