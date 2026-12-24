#!/usr/bin/env python3.12
"""Run a disposable two-vCPU 5BSD integration worker in the foreground."""
import argparse
import hashlib
import json
import os
import re
import stat
from pathlib import Path
import shutil
import subprocess

try:
    OBJECT_ROOT
except NameError:  # Tests inject a temporary object root without touching the host.
    OBJECT_ROOT = Path('/usr/obj')


def regular_nonsymlink(path, description):
    try:
        mode = path.lstat().st_mode
    except OSError as error:
        raise ValueError(f"cannot inspect {description}: {error}")
    if not stat.S_ISREG(mode):
        raise ValueError(f"{description} must be a regular non-symlink file")


def reject_symlink_components(path, root, description):
    if '..' in path.parts:
        raise ValueError(f'{description} path cannot contain parent traversal')
    candidate = path.absolute()
    anchor = Path(root)
    if not candidate.is_relative_to(anchor):
        raise ValueError(f'{description} must be under {anchor}')
    cursor = anchor
    try:
        root_mode = cursor.lstat().st_mode
    except OSError as error:
        raise ValueError(f'cannot inspect {description} root: {error}')
    if not stat.S_ISDIR(root_mode):
        raise ValueError(f'{description} root must be a real directory')
    for part in candidate.relative_to(anchor).parts:
        cursor = cursor / part
        try:
            mode = cursor.lstat().st_mode
        except FileNotFoundError:
            continue
        except OSError as error:
            raise ValueError(f'cannot inspect {description}: {error}')
        if stat.S_ISLNK(mode):
            raise ValueError(f'{description} path contains a symlink')


def open_readonly_nofollow(path, description):
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags)
    metadata = os.fstat(fd)
    if not stat.S_ISREG(metadata.st_mode):
        os.close(fd)
        raise ValueError(f'{description} must be a regular file')
    return fd, metadata


def hash_fd(fd):
    digest = hashlib.sha256()
    os.lseek(fd, 0, os.SEEK_SET)
    while True:
        block = os.read(fd, 1024 * 1024)
        if not block:
            break
        digest.update(block)
    os.lseek(fd, 0, os.SEEK_SET)
    return digest.hexdigest()


def snapshot_binding(work, receipt_path, expected_receipt_sha256):
    if not re.fullmatch(r'[0-9a-f]{64}', expected_receipt_sha256 or ''):
        raise ValueError('--export-receipt-sha256 must be 64 lowercase hex digits')
    receipt_fd, _ = open_readonly_nofollow(receipt_path, 'export receipt')
    try:
        receipt_data = bytearray()
        while True:
            block = os.read(receipt_fd, 1024 * 1024)
            if not block:
                break
            receipt_data.extend(block)
        receipt_sha = hashlib.sha256(receipt_data).hexdigest()
        if receipt_sha != expected_receipt_sha256:
            raise ValueError('export receipt SHA256 does not match the supplied pin')
        receipt = json.loads(receipt_data)
    except (OSError, ValueError) as error:
        raise ValueError(f'cannot parse export receipt: {error}')
    finally:
        os.close(receipt_fd)
    if receipt.get('schema') != 1 or receipt.get('result') != 'WORKER_IMAGE_BUILT_AND_EXPORTED_HASH_VERIFIED':
        raise ValueError('export receipt is not a successful worker image export')
    image = receipt.get('image', {})
    inputs = receipt.get('inputs', {})
    image_sha = image.get('sha256')
    inputs_sha = inputs.get('inputs_sha256')
    if not re.fullmatch(r'[0-9a-f]{64}', image_sha or '') or not re.fullmatch(r'[0-9a-f]{64}', inputs_sha or ''):
        raise ValueError('export receipt lacks valid image or inputs SHA256')
    if (image.get('guest_sha256') != image_sha
            or image.get('guest_host_sha256_match') is not True
            or image.get('zstd_test') != 'PASS'
            or not isinstance(image.get('logical_bytes'), int)
            or image['logical_bytes'] <= 0):
        raise ValueError('export receipt image evidence is incomplete or inconsistent')
    image_path = work / 'guest.img'
    inputs_path = work / 'inputs.json'
    image_fd, image_metadata = open_readonly_nofollow(image_path, 'worker image')
    try:
        inputs_fd, _ = open_readonly_nofollow(inputs_path, 'worker inputs')
    except Exception:
        os.close(image_fd)
        raise
    try:
        if image_metadata.st_size != image.get('logical_bytes'):
            raise ValueError('worker image logical size does not match export receipt')
        if hash_fd(image_fd) != image_sha:
            raise ValueError('worker image SHA256 does not match export receipt')
        if hash_fd(inputs_fd) != inputs_sha:
            raise ValueError('worker inputs SHA256 does not match export receipt')
    except Exception:
        os.close(image_fd)
        raise
    finally:
        os.close(inputs_fd)
    os.set_inheritable(image_fd, True)
    return ({'receipt_sha256': receipt_sha, 'image_sha256': image_sha,
             'inputs_sha256': inputs_sha, 'logical_bytes': image['logical_bytes']}, image_fd)


p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--ssh-port', type=int, default=22241)
network = p.add_mutually_exclusive_group()
network.add_argument('--control-plane-link-port', type=int)
network.add_argument('--switch-socket', type=Path, help='private VDE switch directory under /usr/obj')
p.add_argument('--node-id', type=int, help='unique 1..254 NIC identity; required with a shared switch')
p.add_argument('--snapshot', action='store_true',
               help='use pinned export in QEMU snapshot mode; requires a quiescent source workdir and disables the monitor')
p.add_argument('--export-receipt', type=Path,
               help='successful worker export.json that binds guest.img and inputs.json')
p.add_argument('--export-receipt-sha256',
               help='independent SHA256 pin for --export-receipt; required with --snapshot')
p.add_argument('--print-command', action='store_true', help='validate and print command without starting QEMU or writing launch evidence')
a = p.parse_args()

try:
    reject_symlink_components(a.work, OBJECT_ROOT, 'worker directory')
    b = a.work.absolute()
    if not b.exists():
        raise ValueError('worker directory does not exist')
    work_stat = b.stat()
    if (not stat.S_ISDIR(work_stat.st_mode) or work_stat.st_uid != os.getuid()
            or stat.S_IMODE(work_stat.st_mode) != 0o700):
        raise ValueError('worker directory must be user-owned and mode 0700')
    for required in ('guest.img', 'inputs.json'):
        regular_nonsymlink(b / required, required)
    if a.snapshot and (a.export_receipt is None or a.export_receipt_sha256 is None):
        raise ValueError('--snapshot requires --export-receipt and --export-receipt-sha256')
    if not a.snapshot and (a.export_receipt is not None or a.export_receipt_sha256 is not None):
        raise ValueError('export receipt options are accepted only with --snapshot')
    binding = None
    image_fd = None
    if a.snapshot:
        reject_symlink_components(a.export_receipt, OBJECT_ROOT, 'export receipt')
        binding, image_fd = snapshot_binding(b, a.export_receipt, a.export_receipt_sha256)
    for name in ('serial.log', 'run-command.json', 'qemu.log', 'monitor.sock'):
        try:
            (b / name).lstat()
        except FileNotFoundError:
            continue
        raise ValueError(f'worker evidence path already exists: {name}')
except (OSError, ValueError) as error:
    p.error(str(error))

if not all(1024 <= n <= 65535 for n in [a.ssh_port, a.control_plane_link_port if a.control_plane_link_port is not None else 22443]):
    p.error('ports must be unprivileged TCP ports')
if ',' in str(b) or '\n' in str(b):
    p.error('worker path cannot contain QEMU option delimiters')
node_id = a.node_id if a.node_id is not None else 1
if not 1 <= node_id <= 254:
    p.error('node-id must be 1..254')
if a.switch_socket is not None:
    if a.node_id is None:
        p.error('shared switch requires an explicit unique node-id')
    try:
        reject_symlink_components(a.switch_socket, OBJECT_ROOT, 'switch directory')
    except ValueError as error:
        p.error(str(error))
    switch = a.switch_socket.absolute()
    if not switch.is_relative_to(OBJECT_ROOT) or ',' in str(switch) or '\n' in str(switch):
        p.error('private switch must be under /usr/obj without QEMU option delimiters')
    try:
        directory = switch.stat()
        control = (switch / 'ctl').lstat()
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
 '-object','rng-random,id=rng0,filename=/dev/urandom',
 '-device','virtio-rng-pci,rng=rng0']
if a.snapshot:
    cmd += ['-add-fd', f'fd={image_fd},set=0',
            '-drive', 'file=/dev/fdset/0,format=raw,if=virtio,snapshot=on']
else:
    cmd += ['-drive', f'file={b}/guest.img,format=raw,if=virtio']
cmd += [
 '-netdev',f'user,id=nat,hostfwd=tcp:127.0.0.1:{a.ssh_port}-:22',
 '-device',f'virtio-net-pci,netdev=nat,mac=52:54:00:55:{node_id:02x}:01',
 '-netdev',cluster_backend,
 '-device',f'virtio-net-pci,netdev=cluster,mac=52:54:00:55:{node_id:02x}:02',
 '-display','none','-monitor','none' if a.snapshot else 'unix:'+str(b)+'/monitor.sock,server=on,wait=off',
 '-serial',f'file:{b}/serial.log']
if a.print_command:
    print(json.dumps({'command': cmd, 'cpus': 2, 'node_id': node_id,
                      'snapshot': a.snapshot, 'export_binding': binding,
                      'started': False}, indent=2))
    if image_fd is not None:
        os.close(image_fd)
    raise SystemExit(0)

record = {'command':cmd,'cpus':2,'memory_mib':2048,'snapshot':a.snapshot,
          'scope':'experimental worker; runtime/node/workload checks recorded separately'}
if binding is not None:
    record['export_binding'] = binding
    record['source_assumption'] = ('Image and inputs were hash-checked immediately before launch. '
        'QEMU receives the already-open image descriptor through its fdset interface, binding '
        'the verified inode. Keep the workdir quiescent: a same-UID process can still mutate '
        'that inode after hashing.')
for name, payload in (('run-command.json', json.dumps(record, indent=2)+'\n'),):
    fd = os.open(b / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(payload)
fd = os.open(b / 'qemu.log', os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
try:
    with os.fdopen(fd, 'wb') as log:
        kwargs = {'stdout': log, 'stderr': subprocess.STDOUT}
        if image_fd is not None:
            kwargs['pass_fds'] = (image_fd,)
        result = subprocess.call(cmd, **kwargs)
finally:
    if image_fd is not None:
        os.close(image_fd)
raise SystemExit(result)
