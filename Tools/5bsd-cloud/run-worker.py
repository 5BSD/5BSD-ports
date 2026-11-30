#!/usr/bin/env python3.12
"""Run a disposable two-vCPU 5BSD integration worker in the foreground."""
import argparse
import json
import os
import stat
from pathlib import Path
import shutil
import subprocess
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--ssh-port', type=int, default=22241)
network = p.add_mutually_exclusive_group()
network.add_argument('--control-plane-link-port', type=int)
network.add_argument('--switch-socket', type=Path, help='private VDE switch directory under /usr/obj')
p.add_argument('--node-id', type=int, help='unique 1..254 NIC identity; required with a shared switch')
p.add_argument('--print-command', action='store_true', help='validate and print command without starting QEMU or writing launch evidence')
a = p.parse_args()
b = a.work.resolve()
if not b.is_relative_to('/usr/obj') or not all((b/f).is_file() for f in ['guest.img','inputs.json']):
    p.error('expected a prepared worker under /usr/obj')
if not all(1024 <= n <= 65535 for n in [a.ssh_port, a.control_plane_link_port if a.control_plane_link_port is not None else 22443]):
    p.error('ports must be unprivileged TCP ports')
if (b/'serial.log').exists():
    p.error('archive existing run evidence before restarting the guest')
if ',' in str(b) or '\n' in str(b):
    p.error('worker path cannot contain QEMU option delimiters')
node_id = a.node_id if a.node_id is not None else 1
if not 1 <= node_id <= 254:
    p.error('node-id must be 1..254')
if a.switch_socket is not None:
    if a.node_id is None:
        p.error('shared switch requires an explicit unique node-id')
    switch = a.switch_socket.resolve()
    if not switch.is_relative_to('/usr/obj') or ',' in str(switch) or '\n' in str(switch):
        p.error('private switch must be under /usr/obj without QEMU option delimiters')
    try:
        directory = switch.stat()
        control = (switch / 'ctl').stat()
    except OSError as error:
        p.error('cannot inspect switch: ' + str(error))
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid()
            or stat.S_IMODE(directory.st_mode) != 0o700
            or not stat.S_ISSOCK(control.st_mode) or control.st_uid != os.getuid()
            or stat.S_IMODE(control.st_mode) != 0o600):
        p.error('switch must be user-owned, directory 0700, control socket 0600')
    cluster_backend = 'vde,id=cluster,sock=' + str(switch)
else:
    link_port = a.control_plane_link_port if a.control_plane_link_port is not None else 22443
    cluster_backend = 'socket,id=cluster,connect=127.0.0.1:' + str(link_port)
qemu = shutil.which('qemu-system-x86_64')
if qemu is None: p.error('QEMU is required')
cmd = [qemu,'-accel','tcg','-machine','q35','-cpu','max','-m','2048','-smp','2',
 '-drive',f'file={b}/guest.img,format=raw,if=virtio',
 '-netdev',f'user,id=nat,hostfwd=tcp:127.0.0.1:{a.ssh_port}-:22',
 '-device',f'virtio-net-pci,netdev=nat,mac=52:54:00:55:{node_id:02x}:01',
 '-netdev',cluster_backend,
 '-device',f'virtio-net-pci,netdev=cluster,mac=52:54:00:55:{node_id:02x}:02',
 '-display','none','-monitor',f'unix:{b}/monitor.sock,server=on,wait=off',
 '-serial',f'file:{b}/serial.log']
if a.print_command:
    print(json.dumps({'command': cmd, 'cpus': 2, 'node_id': node_id, 'started': False}, indent=2))
    raise SystemExit(0)
(b/'run-command.json').write_text(json.dumps({'command':cmd,'cpus':2,'memory_mib':2048,
 'scope':'experimental worker; runtime/node/workload checks recorded separately'},indent=2)+'\n')
with (b/'qemu.log').open('wb') as log:
    raise SystemExit(subprocess.call(cmd,stdout=log,stderr=subprocess.STDOUT))
