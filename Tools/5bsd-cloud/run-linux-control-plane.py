#!/usr/bin/env python3.12
"""Run a prepared disposable stock Linux control plane or worker (foreground)."""
import argparse
import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path
import shutil
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--ssh-port', type=int, help='default: control-plane 22240, worker 22243')
p.add_argument('--worker-link-port', type=int, help='default: control-plane listens on 22443, worker connects to 22444')
p.add_argument('--switch', type=Path, help='private VDE switch; replaces the point-to-point link')
p.add_argument('--cpus', type=int, default=2, help='guest vCPUs, 1..16; default 2')
p.add_argument('--memory-mib', type=int, help='guest memory in MiB, 1024..16384; role-specific default')
a = p.parse_args()
b = Path(os.path.abspath(a.work))
if (not b.is_relative_to('/usr/obj') or b.is_symlink() or
        any(parent.is_symlink() for parent in b.parents if parent == Path('/usr/obj') or parent.is_relative_to('/usr/obj'))):
    p.error('workdir must be a nonsymlink path under /usr/obj')
if not all((b / f).is_file() and not (b / f).is_symlink() for f in ['seed.iso', 'guest.qcow2', 'inputs.json']):
    p.error('expected a prepared guest under /usr/obj')
inputs_raw = (b / 'inputs.json').read_bytes()
inputs = json.loads(inputs_raw)
with (b / 'seed.iso').open('rb') as stream:
    seed_digest = hashlib.file_digest(stream, 'sha256').hexdigest()
if inputs.get('seed_iso_sha256') != seed_digest:
    p.error('seed ISO does not match prepared inputs')
role = inputs.get('role', 'control-plane')
if role not in ('control-plane', 'worker'):
    p.error('invalid prepared role')
worker = role == 'worker'
mac_prefix = inputs.get('mac_prefix', '52:54:00:55:03' if worker else '52:54:00:55:00')
if not isinstance(mac_prefix, str) or not re.fullmatch(r'(?:[0-9a-f]{2}:){4}[0-9a-f]{2}', mac_prefix) or int(mac_prefix[:2], 16) & 3 != 2:
    p.error('invalid prepared MAC prefix')
if a.switch and a.worker_link_port is not None:
    p.error('--switch and --worker-link-port are mutually exclusive')
if not 1 <= a.cpus <= 16 or (a.memory_mib is not None and not 1024 <= a.memory_mib <= 16384):
    p.error('guest resources must be 1..16 vCPUs and 1024..16384 MiB')
memory = a.memory_mib if a.memory_mib is not None else (2048 if worker else 3072)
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
if any((b / f).exists() or (b / f).is_symlink() for f in ('serial.log', 'run-command.json')):
    p.error('serial.log or run-command.json already exists; use a fresh prepared fixture')
cmd = [qemu, '-accel', 'tcg', '-machine', 'q35', '-cpu', 'max', '-m', str(memory), '-smp', str(a.cpus),
 '-object', 'rng-random,id=rng0,filename=/dev/urandom',
 '-device', 'virtio-rng-pci,rng=rng0',
 '-drive', f'file={b}/guest.qcow2,format=qcow2,if=virtio',
 '-drive', f'file={b}/seed.iso,format=raw,media=cdrom,readonly=on',
 '-netdev', f'user,id=nat,hostfwd=tcp:127.0.0.1:{a.ssh_port}-:22',
 '-device', f'virtio-net-pci,netdev=nat,mac={mac_prefix}:01',
 '-netdev', cluster_netdev,
 '-device', f'virtio-net-pci,netdev=cluster,mac={mac_prefix}:02',
 '-display', 'none', '-monitor', f'unix:{b}/monitor.sock,server=on,wait=off',
 '-serial', f'file:{b}/serial.log']
with (b / 'qemu.log').open('wb') as log:
    started_at_ns = time.time_ns()
    record = {'command': cmd, 'qemu_pid': None, 'started_at_ns': started_at_ns, 'ssh_port': a.ssh_port,
     'serial_path': str(b / 'serial.log'), 'seed_iso_sha256': seed_digest,
     'inputs_sha256': hashlib.sha256(inputs_raw).hexdigest(),
     'cpus': a.cpus, 'memory_mib': memory, 'role': role,
     'status': 'STARTING', 'scope': 'recorded QEMU argv and live process; not verified boot'}
    with (b / 'run-command.json').open('x') as stream:
        stream.write(json.dumps(record, indent=2) + '\n')
    process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
    record.update({'qemu_pid': process.pid, 'status': 'RUNNING'})
    try:
        with (b / 'run-command.json').open('w') as stream:
            stream.write(json.dumps(record, indent=2) + '\n')
    except BaseException:
        process.terminate()
        process.wait()
        raise
    raise SystemExit(process.wait())
