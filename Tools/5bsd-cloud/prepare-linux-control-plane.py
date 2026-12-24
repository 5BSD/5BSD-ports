#!/usr/bin/env python3.12
"""Prepare a stock Linux VM overlay from an already verified Ubuntu cloud image."""
import argparse
import hashlib
import ipaddress
import re
import json
from pathlib import Path
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--role', choices=('control-plane', 'worker'), default='control-plane')
p.add_argument('--image', type=Path, required=True)
p.add_argument('--sha256', required=True, help='digest from authenticated image manifest')
p.add_argument('--hostname')
p.add_argument('--node-ip')
p.add_argument('--mac-prefix')
p.add_argument('--pod-cidr', default='10.244.0.0/16')
a = p.parse_args()
worker = a.role == 'worker'
hostname = a.hostname or ('linux-native-worker' if worker else 'linux-control-plane')
mac_prefix = a.mac_prefix or ('52:54:00:55:03' if worker else '52:54:00:55:00')
node_ip = a.node_ip or ('172.30.56.2' if worker else '172.30.55.1')
if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', hostname):
    p.error('DNS-label hostname required')
if not re.fullmatch(r'(?:[0-9a-f]{2}:){4}[0-9a-f]{2}', mac_prefix) or int(mac_prefix[:2], 16) & 3 != 2:
    p.error('locally administered unicast five-octet MAC prefix required')
try:
    node = ipaddress.IPv4Address(node_ip)
    network = ipaddress.IPv4Network(node_ip + '/24', strict=False)
    pods = ipaddress.IPv4Network(a.pod_cidr)
except ValueError as error:
    p.error(str(error))
nat = ipaddress.IPv4Network('10.0.2.0/24')
private = [ipaddress.IPv4Network(value) for value in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')]
if not any(node in block for block in private) or node in (network.network_address, network.broadcast_address) or network.overlaps(nat):
    p.error('private host address outside the QEMU NAT subnet required')
if not any(pods.subnet_of(block) for block in private) or not 16 <= pods.prefixlen <= 24 or pods.overlaps(network) or pods.overlaps(nat):
    p.error('private /16../24 pod network disjoint from node and NAT networks required')
b = a.work.resolve()
image = a.image.resolve()
if not b.is_relative_to('/usr/obj') or b.exists():
    p.error('--work must be a new directory under /usr/obj')
with image.open('rb') as f:
    digest = hashlib.file_digest(f, 'sha256').hexdigest()
if digest != a.sha256:
    p.error('image hash mismatch')
b.mkdir(mode=0o700, parents=True)
seed = b / 'seed'
seed.mkdir()
subprocess.run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-C',
                '5bsd-cloud-disposable', '-f', str(b / 'id_ed25519')], check=True)
key = (b / 'id_ed25519.pub').read_text().strip()
script = Path(__file__).with_name('linux-control-plane-bootstrap.sh').read_text()
startup = Path(__file__).with_name('guest-linux-containerd-startup.sh').read_text()
config = {'hostname': hostname, 'ssh_pwauth': False,
 'users': [{'name': 'tester', 'sudo': 'ALL=(ALL) NOPASSWD:ALL',
            'shell': '/bin/bash', 'ssh_authorized_keys': [key]}],
 'write_files': [
  {'path': '/etc/5bsd-cloud-disposable', 'content': 'disposable VM\n'},
  {'path': '/usr/local/sbin/bootstrap-control-plane', 'permissions': '0700',
   'content': script},
  {'path': '/usr/local/sbin/configure-5bsd-tcg-containerd', 'permissions': '0700',
   'content': startup}],
 'runcmd': [['bash', '-c', '/usr/local/sbin/bootstrap-control-plane '+a.role+' '+node_ip+' '+str(pods)+' > '
             '/var/log/kubernetes-bootstrap.log 2>&1; result=$?; '
             'echo '+('WORKER' if worker else 'CONTROL_PLANE')+'_BOOTSTRAP_EXIT=$result >/dev/ttyS0; exit $result']]}
(seed / 'user-data').write_text('#cloud-config\n' + json.dumps(config, indent=2) + '\n')
instance_id = '5bsd-k8s-' + hostname
(seed / 'meta-data').write_text('instance-id: '+instance_id+'\nlocal-hostname: '+hostname+'\n')
network = {'version': 2, 'ethernets': {
 'nat0': {'match': {'macaddress': mac_prefix+':01'}, 'set-name': 'nat0', 'dhcp4': True},
 'cluster0': {'match': {'macaddress': mac_prefix+':02'}, 'set-name': 'cluster0',
              'addresses': [node_ip+'/24']}}}
(seed / 'network-config').write_text(json.dumps(network, indent=2) + '\n')
subprocess.run(['makefs', '-t', 'cd9660', '-o', 'rockridge,label=cidata',
                str(b / 'seed.iso'), str(seed)], check=True)
subprocess.run(['qemu-img', 'create', '-f', 'qcow2', '-F', 'qcow2', '-b', str(image),
                str(b / 'guest.qcow2'), '16G'], check=True)
(b / 'inputs.json').write_text(json.dumps({'image': str(image), 'sha256': digest,
 'bootstrap_sha256': hashlib.sha256(script.encode()).hexdigest(),
 'containerd_startup_sha256': hashlib.sha256(startup.encode()).hexdigest(),
 'role': a.role, 'node_ip': node_ip, 'mac_prefix': mac_prefix, 'hostname': hostname, 'pod_cidr': str(pods),
 'scope': 'stock Linux Kubernetes '+a.role+' fixture; join/readiness assessed separately'}, indent=2) + '\n')
