#!/usr/bin/env python3.12
"""Launch one verified disposable native control-plane image on a private switch."""
import argparse
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def build_command(work, switch, ssh_port, node_id, qemu):
    work, switch = Path(work), Path(switch)
    if not 1024 <= ssh_port <= 65535 or not 1 <= node_id <= 254:
        raise ValueError('unprivileged SSH port and node ID 1..254 required')
    if any(c in str(path) for path in (work, switch) for c in (',', '\n')):
        raise ValueError('QEMU path contains option delimiter')
    return [qemu, '-accel', 'tcg', '-machine', 'q35', '-cpu', 'max', '-m', '3072', '-smp', '2',
            '-object', 'rng-random,id=rng0,filename=/dev/urandom', '-device', 'virtio-rng-pci,rng=rng0',
            '-drive', f'file={work}/guest.img,format=raw,if=virtio',
            '-netdev', f'user,id=nat,hostfwd=tcp:127.0.0.1:{ssh_port}-:22',
            '-device', f'virtio-net-pci,netdev=nat,mac=52:54:00:55:{node_id:02x}:01',
            '-netdev', f'vde,id=cluster,sock={switch}',
            '-device', f'virtio-net-pci,netdev=cluster,mac=52:54:00:55:{node_id:02x}:02',
            '-display', 'none', '-monitor', f'unix:{work}/monitor.sock,server=on,wait=off',
            '-serial', f'file:{work}/serial.log']


def verify_image(work, ssh_port):
    work = Path(work)
    if work.is_symlink() or not work.is_dir():
        raise ValueError('image work directory must be real')
    result, image, hosts = (work / name for name in ('result.json', 'guest.img', 'known_hosts'))
    for path in (result, image, hosts):
        if path.is_symlink() or not path.is_file():
            raise ValueError('image receipt, image and host key must be regular files')
    report = json.loads(result.read_text())
    if report.get('result') != 'BUILT_NOT_BOOTED':
        raise ValueError('source-bound CP image build receipt required')
    if sha(image) != report.get('guest_image_sha256') or sha(hosts) != report.get('known_hosts_sha256'):
        raise ValueError('image or host-key digest differs from build receipt')
    line = hosts.read_text().splitlines()
    if len(line) != 1 or not re.fullmatch(r'\[127\.0\.0\.1\]:' + str(ssh_port) +
                                          r' ssh-ed25519 [A-Za-z0-9+/]+={0,2}', line[0]):
        raise ValueError('host key does not match selected SSH port')
    try:
        blob = base64.b64decode(line[0].split()[2], validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError('invalid encoded host key') from error
    if len(blob) != 51 or blob[:15] != b'\x00\x00\x00\x0bssh-ed25519' or blob[15:19] != b'\x00\x00\x00\x20':
        raise ValueError('invalid ed25519 host key structure')
    return {'build_report_sha256': sha(result), 'image_sha256': report['guest_image_sha256'],
            'known_hosts_sha256': report['known_hosts_sha256']}


def verify_switch(switch):
    switch = Path(switch)
    if switch.is_symlink():
        raise ValueError('switch path must not be a symlink')
    directory, control = switch.lstat(), (switch / 'ctl').lstat()
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid() or
            stat.S_IMODE(directory.st_mode) != 0o700 or not stat.S_ISSOCK(control.st_mode) or
            control.st_uid != os.getuid() or stat.S_IMODE(control.st_mode) != 0o600):
        raise ValueError('switch must have user-owned directory 0700 and control socket 0600')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--switch-socket', type=Path, required=True)
    parser.add_argument('--ssh-port', type=int, required=True)
    parser.add_argument('--node-id', type=int, required=True,
                        help='unique NIC identity for the whole lab switch')
    parser.add_argument('--print-command', action='store_true')
    args = parser.parse_args()
    work, switch = args.work.absolute(), args.switch_socket.absolute()
    if (work != work.resolve() or switch != switch.resolve() or
            not work.is_relative_to('/usr/obj') or not switch.is_relative_to('/usr/obj')):
        parser.error('real image and switch paths under /usr/obj required')
    if any((work / name).exists() or (work / name).is_symlink()
           for name in ('serial.log', 'qemu.log', 'run-command.json', 'monitor.sock')):
        parser.error('existing launch evidence must be preserved')
    try:
        evidence = verify_image(work, args.ssh_port)
        verify_switch(switch)
        qemu = shutil.which('qemu-system-x86_64')
        if not qemu:
            raise ValueError('QEMU unavailable')
        cmd = build_command(work, switch, args.ssh_port, args.node_id, qemu)
    except (ValueError, OSError, json.JSONDecodeError) as error:
        parser.error(str(error))
    receipt = {'command': cmd, 'cpus': 2, 'memory_mib': 3072, 'node_id': args.node_id,
               'scope': 'source-bound disposable CP guest launch; no runtime or cluster proof', **evidence}
    if args.print_command:
        print(json.dumps({'started': False, **receipt}, indent=2))
        return 0
    os.umask(0o077)
    with (work / 'run-command.json').open('x') as stream:
        json.dump(receipt, stream, indent=2); stream.write('\n')
    with (work / 'qemu.log').open('xb') as log:
        return subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT)


if __name__ == '__main__':
    raise SystemExit(main())
