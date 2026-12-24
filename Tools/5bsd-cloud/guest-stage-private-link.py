#!/usr/bin/env python3.12
"""Stage a disposable worker's private-link address for its next boot.

This changes rc.conf only. It does not restart networking or prove connectivity.
Supply every cluster pod, service and host network as an exclusion.
"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path('/')
RC = Path('/etc/rc.conf')
STATE = Path('/root/5bsd-private-link-transition')
CRI = ['crictl', '--runtime-endpoint', 'unix:///var/run/crio/crio.sock', '--timeout', '120s']
PRIVATE = tuple(ipaddress.IPv4Network(x) for x in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
OLD = ipaddress.IPv4Interface('172.30.55.2/24')


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def parse_addresses(text):
    result = []
    name = None
    for line in text.splitlines():
        if line and not line[0].isspace():
            name = line.split(':', 1)[0]
        if re.match(r'^\s*inet\s', line):
            m = re.match(r'^\s*inet\s+(\d+\.\d+\.\d+\.\d+)\s+netmask\s+(0x[0-9a-fA-F]+|\d+\.\d+\.\d+\.\d+)(?:\s|$)', line)
            if not name or not m:
                raise RuntimeError('unrecognized interface address')
            mask = m.group(2)
            if mask.startswith('0x'):
                mask = str(ipaddress.IPv4Address(int(mask, 16)))
            result.append((name, ipaddress.IPv4Interface(m.group(1) + '/' + mask)))
    return result


def atomic(path, data, mode):
    fd, name = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def validate(address, peer, excludes):
    target = ipaddress.IPv4Interface(address)
    peer = ipaddress.IPv4Address(peer)
    exclusions = [ipaddress.IPv4Network(x, strict=True) for x in excludes]
    if (target.network.prefixlen != 24 or not any(target.network.subnet_of(x) for x in PRIVATE)
        or target.ip in (target.network.network_address, target.network.broadcast_address)
        or peer not in target.network or peer in (target.ip, target.network.network_address, target.network.broadcast_address)
        or target.network.overlaps(OLD.network) or not exclusions
        or any(target.network.overlaps(n) for n in exclusions)):
        raise ValueError('require a distinct RFC1918 /24, usable distinct peer and node addresses, and non-overlapping exclusions')
    return target, peer


def stage(address, peer, excludes, hostname):
    target, peer = validate(address, peer, excludes)
    if os.geteuid() != 0 or not (ROOT / 'tests/5bsd-cloud-disposable').is_file():
        raise RuntimeError('root and disposable guest marker required')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', hostname) or command('hostname') != hostname:
        raise RuntimeError('expected worker hostname does not match')
    if command('sysctl', '-n', 'kern.mac_capability_isolation.enforce') != '1':
        raise RuntimeError('enforcing guest required')
    for argv, expected in [(['service', 'kubelet', 'onestatus'], 1), (['pgrep', '-x', 'kubelet'], 1)]:
        if subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != expected:
            raise RuntimeError('kubelet running or process/service inventory failed')
    if command(*CRI, 'pods', '-q') or command(*CRI, 'ps', '-a', '-q') or command('jls', '-h', 'jid') != 'jid':
        raise RuntimeError('empty CRI and jail inventory required')
    addresses = parse_addresses(command('ifconfig', '-a'))
    if [a for name, a in addresses if name == 'vtnet1'] != [OLD]:
        raise RuntimeError('vtnet1 must have exactly the expected old IPv4 address')
    if any(a.network.overlaps(target.network) for _, a in addresses):
        raise RuntimeError('target overlaps an existing interface network')
    # A pre-existing non-default route to the new link conflicts with the plan.
    # Probe representative endpoints; an operator must still inspect other routes.
    for candidate in (target.network.network_address, target.ip, peer, target.network.broadcast_address):
        fields = dict(line.strip().split(':', 1) for line in command('route', '-n', 'get', str(candidate)).splitlines() if ':' in line)
        if fields.get('destination', '').strip() not in ('default', '0.0.0.0') or fields.get('mask', '').strip() not in ('default', '0.0.0.0'):
            raise RuntimeError('target address has a pre-existing non-default route: ' + str(candidate))
    # Refuse previously joined workers and persistent network overrides.
    for p in (ROOT / 'etc/kubernetes/kubelet.conf', ROOT / 'usr/local/etc/kubernetes/kubelet.conf', ROOT / 'var/db/kubelet/kubeconfig'):
        if p.exists(): raise RuntimeError('joined worker configuration present: ' + str(p))
    local = ROOT / 'etc/rc.conf.local'
    fragments = ROOT / 'etc/rc.conf.d'
    if local.exists() or (fragments.exists() and (not fragments.is_dir() or any(fragments.iterdir()))):
        raise RuntimeError('additional rc configuration requires manual review')
    original = RC.read_bytes()
    mode = RC.stat().st_mode & 0o7777
    text = original.decode('utf-8')
    lines = text.splitlines(keepends=True)
    old_line = 'ifconfig_vtnet1_alias0="inet 172.30.55.2/24"\n'
    link_settings = ('ifconfig_vtnet1="up"\n', 'ifconfig_vtnet1="ether 52:54:00:55:01:02"\n')
    present = [line for line in link_settings if lines.count(line) == 1]
    if lines.count(old_line) != 1 or len(present) != 1:
        raise RuntimeError('expected one canonical vtnet1 address and link setting')
    if any(('ifconfig_vtnet1' in line or '172.30.55.2' in line) and line not in (old_line, present[0]) for line in lines):
        raise RuntimeError('additional link configuration or old address reference in rc.conf')
    updated = text.replace(old_line, 'ifconfig_vtnet1_alias0="inet ' + str(target) + '"\n').encode()
    STATE.mkdir(mode=0o700)
    atomic(STATE / 'rc.conf.before', original, 0o600)
    report = {'result': 'RUNNING', 'old': str(OLD), 'target': str(target), 'peer': str(peer), 'exclusions': excludes,
              'scope': 'persistent rc.conf only; next boot, routes, peer uniqueness and traffic unverified'}
    def save(): atomic(STATE / 'result.json', (json.dumps(report, indent=2) + '\n').encode(), 0o600)
    save()
    try:
        atomic(RC, updated, mode)
        if RC.read_bytes() != updated or (RC.stat().st_mode & 0o7777) != mode:
            raise RuntimeError('persistent configuration verification failed')
        report['result'] = 'STAGED_RESTART_REQUIRED'
        save()
        return report
    except Exception as error:
        failures = []
        try:
            atomic(RC, original, mode)
            if RC.read_bytes() != original: raise RuntimeError('restored bytes differ')
        except Exception as exc: failures.append(str(exc))
        report.update(result='FAILED_ROLLBACK_INCOMPLETE' if failures else 'FAILED_ROLLED_BACK', error=str(error), rollback_errors=failures)
        save()
        raise RuntimeError(json.dumps(report)) from error


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--address', required=True, help='new worker IPv4 address/prefix')
    p.add_argument('--peer', required=True, help='control plane private-link address')
    p.add_argument('--exclude-cidr', action='append', required=True, help='known cluster pod, service or other network; repeat')
    p.add_argument('--hostname', required=True)
    a = p.parse_args()
    os.environ['PATH'] = '/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin'
    try: print(json.dumps(stage(a.address, a.peer, a.exclude_cidr, a.hostname), indent=2))
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error: p.exit(1, str(error) + '\n')


if __name__ == '__main__': main()
