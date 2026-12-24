#!/usr/bin/env python3
"""Install one routed bridge CNI configuration on a disposable Linux lab node.

This does not install plugins, routes, forwarding, policy, or external SNAT.
Stop kubelet, other CRI clients, and all CNI configuration writers before running.
Every existing CRI sandbox must explicitly report host networking. Config dump checks the default
on-disk containerd configuration, so separately verify the running daemon uses
that configuration. Qualify traffic and runtime discovery afterwards.
"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib

MARKER = Path('/etc/5bsd-cloud-disposable')
CONFIG_DIR = Path('/etc/cni/net.d')
PLUGIN_DIR = Path('/opt/cni/bin')
LEASE_DIR = Path('/var/lib/cni/networks/5bsd-routed-lab')
OUTPUT = '10-5bsd-routed-lab.conflist'


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE).strip()


def host_network_sandboxes(crictl, endpoint):
    prefix = (crictl, '--runtime-endpoint', endpoint)
    inventory = json.loads(run(*prefix, 'pods', '-o', 'json'))
    if not isinstance(inventory, dict) or not isinstance(inventory.get('items'), list):
        raise RuntimeError('invalid CRI sandbox inventory')
    ids = []
    for item in inventory['items']:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not re.fullmatch(r'[0-9a-f]{64}', item['id']):
            raise RuntimeError('invalid CRI sandbox ID')
        ids.append(item['id'])
    if len(set(ids)) != len(ids):
        raise RuntimeError('duplicate CRI sandbox ID')
    for sandbox_id in ids:
        inspection = json.loads(run(*prefix, 'inspectp', sandbox_id))
        status = inspection.get('status', {}) if isinstance(inspection, dict) else {}
        options = status.get('linux', {}).get('namespaces', {}).get('options', {})
        mode = options.get('network')
        if status.get('id') != sandbox_id or not (type(mode) is int and mode == 2 or mode == 'NODE'):
            raise RuntimeError('sandbox does not explicitly prove host networking: ' + sandbox_id)
    return sorted(ids)


def verify_default_containerd():
    pid = run('systemctl', 'show', '--property=MainPID', '--value', 'containerd')
    if not pid.isdigit() or int(pid) <= 1:
        raise RuntimeError('cannot identify running containerd')
    proc = Path('/proc') / pid
    if (proc / 'cmdline').read_bytes().split(b'\0') != [b'/usr/bin/containerd', b'']:
        raise RuntimeError('running containerd does not use the audited default command line')
    if os.readlink(proc / 'exe') != '/usr/bin/containerd':
        raise RuntimeError('running containerd executable mismatch')


def configure(node, cluster, pod, crictl='/usr/local/bin/crictl', endpoint='unix:///run/containerd/containerd.sock'):
    if not re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?', node):
        raise ValueError('invalid node name')
    cluster, pod = (ipaddress.IPv4Network(x, strict=True) for x in (cluster, pod))
    if not cluster.is_private or not pod.subnet_of(cluster) or pod.prefixlen != 24:
        raise ValueError('expected a private cluster network containing a /24 PodCIDR')
    if os.geteuid() != 0 or not MARKER.is_file():
        raise RuntimeError('root and disposable guest marker required')
    executable = Path(crictl)
    if not executable.is_absolute() or not executable.is_file() or not os.access(executable, os.X_OK):
        raise RuntimeError('an installed absolute executable crictl path is required')
    if not endpoint.startswith('unix:///') or not Path(endpoint[7:]).is_absolute() or '..' in Path(endpoint[7:]).parts:
        raise ValueError('an absolute local unix runtime endpoint is required')
    if run('hostname') != node:
        raise RuntimeError('local hostname does not match node')
    info = json.loads(run('kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=90s', 'get', 'node', node, '-o', 'json'))
    if info.get('metadata', {}).get('name') != node or info.get('spec', {}).get('podCIDR') != str(pod):
        raise RuntimeError('API node PodCIDR mismatch')
    state = subprocess.run(['systemctl', 'is-active', '--quiet', 'kubelet'], check=False)
    if state.returncode != 3:
        raise RuntimeError('kubelet must be inactive (systemctl exit 3)')
    initial = host_network_sandboxes(crictl, endpoint)
    if run('sysctl', '-n', 'net.ipv4.ip_forward') != '1':
        raise RuntimeError('IPv4 forwarding must already be enabled')
    verify_default_containerd()
    dumped = tomllib.loads(run('/usr/bin/containerd', 'config', 'dump'))
    plugins = dumped.get('plugins', {})
    configurations = [entry['cni'] for key in ('io.containerd.cri.v1.runtime', 'io.containerd.grpc.v1.cri')
                      if isinstance((entry := plugins.get(key)), dict) and 'cni' in entry]
    if not configurations or any(not isinstance(cni, dict) for cni in configurations):
        raise RuntimeError('unrecognised containerd CRI CNI configuration')
    for cni in configurations:
        bins = cni.get('bin_dirs', [cni.get('bin_dir')])
        if not isinstance(bins, list) or cni.get('conf_dir') != str(CONFIG_DIR) or bins != [str(PLUGIN_DIR)]:
            raise RuntimeError('containerd dumped CNI paths do not match expected paths')
    if not CONFIG_DIR.is_dir() or CONFIG_DIR.is_symlink() or list(CONFIG_DIR.iterdir()):
        raise RuntimeError('CNI configuration directory must exist and be empty')
    if LEASE_DIR.is_symlink() or (LEASE_DIR.exists() and (not LEASE_DIR.is_dir() or any(LEASE_DIR.iterdir()))):
        raise RuntimeError('existing host-local lease state')
    for plugin in ('bridge', 'host-local', 'loopback', 'portmap'):
        if not os.access(PLUGIN_DIR / plugin, os.X_OK) or not (PLUGIN_DIR / plugin).is_file():
            raise RuntimeError('missing executable CNI plugin: ' + plugin)
    links = json.loads(run('ip', '-j', 'link', 'show'))
    if any(item.get('ifname') == 'cni-5bsd' for item in links):
        raise RuntimeError('lab bridge already exists')
    addresses = json.loads(run('ip', '-j', '-4', 'address', 'show'))
    for interface in addresses:
        for entry in interface.get('addr_info', []):
            if entry.get('family') == 'inet':
                existing = ipaddress.IPv4Interface(str(entry['local']) + '/' + str(entry['prefixlen'])).network
                if existing.overlaps(pod):
                    raise RuntimeError('PodCIDR overlaps an existing interface')
    routes = json.loads(run('ip', '-j', '-4', 'route', 'show', 'table', 'all'))
    for route in routes:
        destination = route.get('dst', 'default')
        if destination == 'default':
            continue
        try:
            network = ipaddress.IPv4Network(destination, strict=False)
        except ValueError:
            raise RuntimeError('unrecognised route destination: ' + destination)
        if network.overlaps(pod):
            raise RuntimeError('PodCIDR overlaps an existing route')
    config = {'cniVersion': '0.4.0', 'name': '5bsd-routed-lab', 'plugins': [
        {'type': 'bridge', 'bridge': 'cni-5bsd', 'isGateway': True,
         'ipMasq': False, 'hairpinMode': True, 'ipam': {'type': 'host-local',
         'ranges': [[{'subnet': str(pod)}]], 'routes': [{'dst': '0.0.0.0/0'}]}},
        {'type': 'portmap', 'capabilities': {'portMappings': True}}]}
    payload = (json.dumps(config, indent=2) + '\n').encode()
    target = CONFIG_DIR / OUTPUT
    if subprocess.run(['systemctl', 'is-active', '--quiet', 'kubelet'], check=False).returncode != 3:
        raise RuntimeError('kubelet became active or state unknown')
    if host_network_sandboxes(crictl, endpoint) != initial:
        raise RuntimeError('CRI sandbox inventory changed during preflight')
    if list(CONFIG_DIR.iterdir()):
        raise RuntimeError('CNI configuration appeared during preflight')
    # O_EXCL prevents overwriting a concurrent writer; keep the partial file
    # invisible to CNI until all bytes are written and synced.
    temp = CONFIG_DIR / ('.5bsd-cni-' + str(os.getpid()))
    created = False
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        created = True
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp, target)
    finally:
        if created:
            temp.unlink()
    print('CNI configuration installed; runtime discovery and traffic remain unverified')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('node', 'cluster', 'pod'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--crictl', default='/usr/local/bin/crictl', help='absolute path to an installed executable crictl')
    parser.add_argument('--runtime-endpoint', default='unix:///run/containerd/containerd.sock')
    args = parser.parse_args()
    configure(args.node, args.cluster, args.pod, args.crictl, args.runtime_endpoint)


if __name__ == '__main__':
    main()
