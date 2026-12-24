#!/usr/bin/env python3.12
"""Prepare a stock Linux VM overlay from an already verified Ubuntu cloud image."""
import argparse
import hashlib
import ipaddress
import re
import json
import os
from pathlib import Path
import subprocess
from linux_control_plane_pins import (APT_INRELEASE_SHA256,
                                       APT_MAIN_AMD64_PACKAGES_XZ_SHA256,
                                       APT_PACKAGES,
                                       APT_SNAPSHOT, KUBERNETES_BINARY_SHA256,
                                       KUBERNETES_VERSION)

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
b = Path(os.path.abspath(a.work))
image = a.image.resolve()
if (not b.is_relative_to('/usr/obj') or b.exists() or
        any(parent.is_symlink() for parent in (b, *b.parents)
            if parent == Path('/usr/obj') or parent.is_relative_to('/usr/obj'))):
    p.error('--work must be a new directory under /usr/obj')
with image.open('rb') as f:
    digest = hashlib.file_digest(f, 'sha256').hexdigest()
if digest != a.sha256:
    p.error('image hash mismatch')
b.mkdir(mode=0o700, parents=True)
if b.stat().st_uid != os.getuid() or (b.stat().st_mode & 0o777) != 0o700:
    p.error('prepared workdir must be owned by this user and mode 0700')
seed = b / 'seed'
seed.mkdir()
subprocess.run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-C',
                '5bsd-cloud-disposable', '-f', str(b / 'id_ed25519')], check=True)
key = (b / 'id_ed25519.pub').read_text().strip()
subprocess.run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-C',
                '5bsd-cloud-control-plane-host', '-f', str(b / 'host_ed25519')], check=True)
host_private = (b / 'host_ed25519').read_text()
host_public = (b / 'host_ed25519.pub').read_text().strip()
script = Path(__file__).with_name('linux-control-plane-bootstrap.sh').read_text()
startup = Path(__file__).with_name('guest-linux-containerd-startup.sh').read_text()
hostkey_emit = ('set -eu; test -s /etc/ssh/ssh_host_ed25519_key; test -s /etc/ssh/ssh_host_ed25519_key.pub; '
                'chmod 0600 /etc/ssh/ssh_host_ed25519_key; chmod 0644 /etc/ssh/ssh_host_ed25519_key.pub; '
                'test "$(ssh-keygen -y -f /etc/ssh/ssh_host_ed25519_key | cut -d " " -f1,2)" = '
                '"$(cut -d " " -f1,2 < /etc/ssh/ssh_host_ed25519_key.pub)"; systemctl restart ssh; '
                'printf "%s\\n" LINUX_CP_HOSTKEY_BEGIN > /dev/ttyS0; '
                'cat /etc/ssh/ssh_host_ed25519_key.pub >> /dev/ttyS0; '
                'printf "%s\\n" LINUX_CP_HOSTKEY_END > /dev/ttyS0')
config = {'hostname': hostname, 'ssh_pwauth': False,
 'package_update': False, 'package_upgrade': False,
 'package_reboot_if_required': False,
 'bootcmd': [['bash', '-c', 'set -eu; systemctl mask --runtime apt-daily.timer apt-daily-upgrade.timer; '
              'systemctl stop apt-daily.timer apt-daily-upgrade.timer; '
              'apt_service_inactive() { local state; state=$(systemctl show --property=ActiveState --value "$1") || return 1; '
              'case "$state" in inactive|failed) return 0 ;; *) return 1 ;; esac; }; '
              'for attempt in $(seq 1 600); do '
              'if apt_service_inactive apt-daily.service && '
              'apt_service_inactive apt-daily-upgrade.service; then break; fi; '
              '[ "$attempt" -lt 600 ] || exit 75; sleep 1; done; '
              'systemctl mask --runtime apt-daily.service apt-daily-upgrade.service; '
              'apt_service_inactive apt-daily.service; '
              'apt_service_inactive apt-daily-upgrade.service']],
 'users': [{'name': 'tester', 'sudo': 'ALL=(ALL) NOPASSWD:ALL',
            'shell': '/bin/bash', 'ssh_authorized_keys': [key]}],
 'write_files': [
  {'path': '/etc/5bsd-cloud-disposable', 'content': 'disposable VM\n'},
  {'path': '/etc/ssh/ssh_host_ed25519_key', 'permissions': '0600', 'content': host_private},
  {'path': '/etc/ssh/ssh_host_ed25519_key.pub', 'permissions': '0644', 'content': host_public+'\n'},
  {'path': '/usr/local/sbin/bootstrap-control-plane', 'permissions': '0700',
   'content': script},
  {'path': '/usr/local/sbin/configure-5bsd-tcg-containerd', 'permissions': '0700',
   'content': startup}],
 'runcmd': [['bash', '-c', hostkey_emit],
            ['bash', '-c', '/usr/local/sbin/bootstrap-control-plane '+a.role+' '+node_ip+' '+str(pods)+' > '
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
with (b / 'seed.iso').open('rb') as f:
 seed_digest = hashlib.file_digest(f, 'sha256').hexdigest()
(b / 'inputs.json').write_text(json.dumps({'image': str(image), 'sha256': digest,
 'bootstrap_sha256': hashlib.sha256(script.encode()).hexdigest(),
 'containerd_startup_sha256': hashlib.sha256(startup.encode()).hexdigest(),
 'apt_snapshot': APT_SNAPSHOT,
 'apt_packages': APT_PACKAGES,
 'apt_inrelease_sha256': APT_INRELEASE_SHA256,
 'apt_main_amd64_packages_xz_sha256': APT_MAIN_AMD64_PACKAGES_XZ_SHA256,
 'kubernetes_version': KUBERNETES_VERSION,
 'kubernetes_binary_sha256': KUBERNETES_BINARY_SHA256,
 'kubernetes_signature_verification': 'not_verified_locally; sig/cert retained in host artifact bundle',
 'hostkey_serial_marker': 'LINUX_CP_HOSTKEY_BEGIN/END',
 'hostkey_emit_sha256': hashlib.sha256(hostkey_emit.encode()).hexdigest(),
 'hostkey_public': host_public,
 'hostkey_public_sha256': hashlib.sha256(host_public.encode()).hexdigest(),
 'seed_iso_sha256': seed_digest,
 'role': a.role, 'node_ip': node_ip, 'mac_prefix': mac_prefix, 'hostname': hostname, 'pod_cidr': str(pods),
 'scope': 'stock Linux Kubernetes '+a.role+' fixture; join/readiness assessed separately'}, indent=2) + '\n')
