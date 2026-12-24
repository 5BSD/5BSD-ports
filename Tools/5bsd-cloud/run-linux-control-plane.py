#!/usr/bin/env python3.12
"""Run a prepared disposable stock Linux control plane or worker (foreground)."""
import argparse
import json
import os
import re
import stat
from pathlib import Path
import shutil
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--ssh-port', type=int, help='default: control-plane 22240, worker 22243')
p.add_argument('--worker-link-port', type=int, help='default: control-plane listens on 22443, worker connects to 22444')
p.add_argument('--cpus', type=int, default=2, help='guest vCPUs (default 2; 4 avoids the etcd wedge seen under host load)')
p.add_argument('--switch', type=Path, help='private VDE switch; replaces the point-to-point link')
a = p.parse_args()
if not 1 <= a.cpus <= 8:
    p.error('--cpus must be 1..8')
b = a.work.resolve()
if not b.is_relative_to('/usr/obj') or not all((b / f).is_file() for f in ['seed.iso', 'guest.qcow2']):
    p.error('expected a prepared guest under /usr/obj')
inputs = json.loads((b / 'inputs.json').read_text()) if (b / 'inputs.json').is_file() else {}
role = inputs.get('role', 'control-plane')
if role not in ('control-plane', 'worker'):
    p.error('invalid prepared role')
worker = role == 'worker'
mac_prefix = inputs.get('mac_prefix', '52:54:00:55:03' if worker else '52:54:00:55:00')
if not isinstance(mac_prefix, str) or not re.fullmatch(r'(?:[0-9a-f]{2}:){4}[0-9a-f]{2}', mac_prefix) or int(mac_prefix[:2], 16) & 3 != 2:
    p.error('invalid prepared MAC prefix')
if a.switch and a.worker_link_port is not None:
    p.error('--switch and --worker-link-port are mutually exclusive')
memory = 2048 if worker else 3072
if a.ssh_port is None: a.ssh_port = 22243 if worker else 22240
if a.worker_link_port is None: a.worker_link_port = 22444 if worker else 22443
link_action = 'connect' if worker else 'listen'
if not all(1024 <= port <= 65535 for port in (a.ssh_port, a.worker_link_port)):
    p.error('ports must be unprivileged TCP ports')
cluster_netdev = f'socket,id=cluster,{link_action}=127.0.0.1:{a.worker_link_port}'
if a.switch:
    switch = a.switch.resolve()
    if not switch.is_relative_to('/usr/obj') or not switch.is_dir():
        p.error('existing private switch under /usr/obj required')
    if switch.stat().st_uid != os.getuid() or stat.S_IMODE(switch.stat().st_mode) != 0o700 or not (switch / 'ctl').is_socket():
        p.error('user-owned 0700 switch with control socket required')
    cluster_netdev = 'vde,id=cluster,sock=' + str(switch)
qemu = shutil.which('qemu-system-x86_64')
if qemu is None:
    p.error('QEMU is required')
if (b / 'serial.log').exists():
    p.error('serial.log already exists; archive previous run evidence before resuming')
cmd = [qemu, '-accel', 'tcg', '-machine', 'q35', '-cpu', 'max', '-m', str(memory), '-smp', str(a.cpus),
 '-drive', f'file={b}/guest.qcow2,format=qcow2,if=virtio',
 '-drive', f'file={b}/seed.iso,format=raw,media=cdrom,readonly=on',
 '-netdev', f'user,id=nat,hostfwd=tcp:127.0.0.1:{a.ssh_port}-:22',
 '-device', f'virtio-net-pci,netdev=nat,mac={mac_prefix}:01',
 '-netdev', cluster_netdev,
 '-device', f'virtio-net-pci,netdev=cluster,mac={mac_prefix}:02',
 '-display', 'none', '-monitor', f'unix:{b}/monitor.sock,server=on,wait=off',
 '-serial', f'file:{b}/serial.log']
(b / 'run-command.json').write_text(json.dumps({'command': cmd, 'cpus': a.cpus,
 'memory_mib': memory, 'role': role, 'scope': role+' fixture; readiness assessed separately'}, indent=2) + '\n')
with (b / 'qemu.log').open('wb') as log:
    raise SystemExit(subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT))
