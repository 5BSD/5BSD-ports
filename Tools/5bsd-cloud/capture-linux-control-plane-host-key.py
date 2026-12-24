#!/usr/bin/env python3.12
"""Pin a Linux lab SSH host key against the QEMU serial console emission."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import tempfile

BEGIN = b'LINUX_CP_HOSTKEY_BEGIN'
END = b'LINUX_CP_HOSTKEY_END'
EXPECTED_EMITTER = ('set -eu; test -s /etc/ssh/ssh_host_ed25519_key; test -s /etc/ssh/ssh_host_ed25519_key.pub; '
                    'chmod 0600 /etc/ssh/ssh_host_ed25519_key; chmod 0644 /etc/ssh/ssh_host_ed25519_key.pub; '
                    'test "$(ssh-keygen -y -f /etc/ssh/ssh_host_ed25519_key | cut -d " " -f1,2)" = '
                    '"$(cut -d " " -f1,2 < /etc/ssh/ssh_host_ed25519_key.pub)"; systemctl restart ssh; '
                    'printf "%s\\n" LINUX_CP_HOSTKEY_BEGIN > /dev/ttyS0; '
                    'cat /etc/ssh/ssh_host_ed25519_key.pub >> /dev/ttyS0; '
                    'printf "%s\\n" LINUX_CP_HOSTKEY_END > /dev/ttyS0')


def public_blob(key_type: str, encoded: str) -> bytes:
    if key_type != 'ssh-ed25519':
        raise ValueError('only Ed25519 host keys are accepted')
    if not re.fullmatch(r'[A-Za-z0-9+/]+={0,2}', encoded):
        raise ValueError('malformed public key base64')
    blob = base64.b64decode(encoded, validate=True)
    if base64.b64encode(blob).decode('ascii') != encoded:
        raise ValueError('non-canonical public key base64')
    if len(blob) < 4:
        raise ValueError('truncated public key blob')
    first_len = struct.unpack('>I', blob[:4])[0]
    offset = 4 + first_len
    if first_len != len(key_type) or blob[4:offset] != key_type.encode() or len(blob) != offset + 4 + 32:
        raise ValueError('invalid Ed25519 public key blob')
    second_len = struct.unpack('>I', blob[offset:offset + 4])[0]
    if second_len != 32:
        raise ValueError('invalid Ed25519 key length')
    return blob


def serial_key(serial: bytes) -> tuple[str, str, bytes]:
    lines = serial.replace(b'\r\n', b'\n').replace(b'\r', b'\n').splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == BEGIN]
    ends = [i for i, line in enumerate(lines) if line.strip() == END]
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0] or ends[0] != starts[0] + 2:
        raise ValueError('serial log must contain one complete host-key marker pair')
    fields = lines[starts[0] + 1].decode('ascii').strip().split()
    if len(fields) < 2 or len(fields) > 3:
        raise ValueError('serial marker does not contain one public key')
    kind, encoded = fields[:2]
    blob = public_blob(kind, encoded)
    return kind, encoded, blob


def scanned_key(scan: bytes, port: int) -> tuple[str, str, bytes]:
    expected_host = f'[127.0.0.1]:{port}'
    records = []
    for raw in scan.splitlines():
        line = raw.decode('ascii').strip()
        if not line or line.startswith('#'):
            continue
        fields = line.split()
        if len(fields) < 3 or fields[0] != expected_host:
            raise ValueError('keyscan returned an unexpected host record')
        kind, encoded = fields[1:3]
        blob = public_blob(kind, encoded)
        records.append((kind, encoded, blob))
    if len(records) != 1:
        raise ValueError('keyscan must return exactly one Ed25519 host key')
    return records[0]


def compare_keys(serial: bytes, scan: bytes, port: int) -> tuple[str, str, bytes]:
    kind, encoded, expected_blob = serial_key(serial)
    scan_kind, _scan_encoded, scan_blob = scanned_key(scan, port)
    if (scan_kind, scan_blob) != (kind, expected_blob):
        raise ValueError('presented SSH key does not match the guest serial console')
    return kind, encoded, expected_blob


def verify_emitter(inputs_raw: bytes, user_data_raw: bytes, work: Path) -> tuple[dict, str]:
    inputs = json.loads(inputs_raw)
    if inputs.get('hostkey_serial_marker') != 'LINUX_CP_HOSTKEY_BEGIN/END':
        raise ValueError('builder inputs do not declare the host-key serial marker')
    text = user_data_raw.decode('utf-8')
    if not text.startswith('#cloud-config\n'):
        raise ValueError('seed is not a cloud-config document')
    config = json.loads(text.split('\n', 1)[1])
    commands = config.get('runcmd')
    if (not isinstance(commands, list) or not commands or
            not isinstance(commands[0], list) or len(commands[0]) != 3 or
            commands[0][:2] != ['bash', '-c'] or not isinstance(commands[0][2], str)):
        raise ValueError('first cloud-init command must emit the guest host key')
    command = commands[0][2]
    if command != EXPECTED_EMITTER:
        raise ValueError('cloud-init host-key emitter differs from the reviewed command')
    digest = hashlib.sha256(command.encode()).hexdigest()
    if inputs.get('hostkey_emit_sha256') != digest:
        raise ValueError('host-key emitter does not match the prepared inputs receipt')
    host_public = inputs.get('hostkey_public')
    if not isinstance(host_public, str):
        raise ValueError('prepared inputs do not pin the generated host public key')
    fields = host_public.strip().split()
    if len(fields) < 2 or fields[0] != 'ssh-ed25519':
        raise ValueError('prepared host public key is malformed')
    public_blob(fields[0], fields[1])
    if inputs.get('hostkey_public_sha256') != hashlib.sha256(host_public.encode()).hexdigest():
        raise ValueError('prepared host public key digest mismatch')
    write_files = config.get('write_files')
    if not isinstance(write_files, list):
        raise ValueError('cloud-init write_files is malformed')
    private_path = '/etc/ssh/ssh_host_ed25519_key'
    public_path = '/etc/ssh/ssh_host_ed25519_key.pub'
    private_entries = [entry for entry in write_files if isinstance(entry, dict) and entry.get('path') == private_path]
    public_entries = [entry for entry in write_files if isinstance(entry, dict) and entry.get('path') == public_path]
    if len(private_entries) != 1 or len(public_entries) != 1:
        raise ValueError('cloud-init must contain exactly one private and public host key')
    private_entry, public_entry = private_entries[0], public_entries[0]
    if (private_entry.get('permissions') != '0600' or public_entry.get('permissions') != '0644' or
            not isinstance(private_entry.get('content'), str) or
            public_entry.get('content') != host_public + '\n'):
        raise ValueError('cloud-init host key file modes or public key differ from prepared inputs')
    fd, private_file = tempfile.mkstemp(prefix='.host-key-verify-', dir=work)
    try:
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                fd = -1
                stream.write(private_entry['content'].encode())
                stream.flush()
                os.fsync(stream.fileno())
        finally:
            if fd >= 0:
                os.close(fd)
        derived = subprocess.run(['ssh-keygen', '-y', '-P', '', '-f', private_file],
                                 capture_output=True, check=True, timeout=10).stdout.decode('ascii').split()
        if len(derived) < 2 or derived[:2] != fields[:2]:
            raise ValueError('seeded private host key does not derive the pinned public key')
    finally:
        try:
            os.unlink(private_file)
        except OSError:
            pass
    return inputs, digest


def verify_launch(inputs: dict, inputs_raw: bytes, seed_raw: bytes, launch_raw: bytes,
                  work: Path, port: int) -> tuple[dict, str]:
    launch = json.loads(launch_raw)
    if launch.get('status') != 'RUNNING':
        raise ValueError('QEMU launch record is not in RUNNING state')
    seed_digest = hashlib.sha256(seed_raw).hexdigest()
    if inputs.get('seed_iso_sha256') != seed_digest:
        raise ValueError('seed ISO digest differs from prepared inputs')
    if launch.get('seed_iso_sha256') != seed_digest:
        raise ValueError('QEMU launch record does not bind the verified seed ISO')
    if launch.get('inputs_sha256') != hashlib.sha256(inputs_raw).hexdigest():
        raise ValueError('QEMU launch record is for different prepared inputs')
    if launch.get('ssh_port') != port or launch.get('serial_path') != str(work / 'serial.log'):
        raise ValueError('QEMU launch record has a different SSH forward or serial log')
    pid = launch.get('qemu_pid')
    started = launch.get('started_at_ns')
    if not isinstance(pid, int) or pid <= 1 or not isinstance(started, int) or started <= 0:
        raise ValueError('QEMU launch record has an invalid process id')
    serial_stat = (work / 'serial.log').stat()
    if serial_stat.st_mtime_ns < started:
        raise ValueError('serial log predates the recorded QEMU launch')
    command = launch.get('command')
    if not isinstance(command, list) or not command or not all(isinstance(arg, str) for arg in command):
        raise ValueError('QEMU launch command is malformed')
    drives = [command[i + 1] for i, arg in enumerate(command[:-1]) if arg == '-drive']
    netdevs = [command[i + 1] for i, arg in enumerate(command[:-1]) if arg == '-netdev']
    serials = [command[i + 1] for i, arg in enumerate(command[:-1]) if arg == '-serial']
    if (sum(value == f'file={work}/seed.iso,format=raw,media=cdrom,readonly=on' for value in drives) != 1 or
            sum(value.startswith(f'file={work}/guest.qcow2,format=qcow2,') for value in drives) != 1 or
            sum(f'hostfwd=tcp:127.0.0.1:{port}-:22' in value for value in netdevs) != 1 or
            serials != [f'file:{work}/serial.log']):
        raise ValueError('QEMU command does not bind this seed, disk, SSH forward, and serial log')
    return launch, hashlib.sha256(launch_raw).hexdigest()


def verify_seed_contents(seed_path: Path, seed_dir: Path) -> str:
    for name in ('user-data', 'meta-data', 'network-config'):
        expected = (seed_dir / name).read_bytes()
        extracted = subprocess.run(['bsdtar', '-xOf', str(seed_path), name],
                                   capture_output=True, check=True, timeout=10).stdout
        if extracted != expected:
            raise ValueError(f'seed ISO member differs from prepared {name}')
    members = subprocess.run(['bsdtar', '-tf', str(seed_path)], capture_output=True,
                             check=True, timeout=10).stdout.decode('utf-8', 'strict').splitlines()
    if sorted(members) not in (['.', 'meta-data', 'network-config', 'user-data'],
                               ['meta-data', 'network-config', 'user-data']):
        raise ValueError('seed ISO contains missing or unexpected members')
    with seed_path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_live_qemu(launch: dict, port: int) -> tuple[str, str, str]:
    pid = launch['qemu_pid']
    command = launch['command']
    proc = subprocess.run(['procstat', '-c', str(pid)], capture_output=True, check=True, timeout=5)
    lines = proc.stdout.decode('utf-8', 'strict').splitlines()
    if len(lines) < 2:
        raise ValueError('procstat returned no command row for QEMU')
    fields = lines[1].split(None, 2)
    if len(fields) != 3 or fields[0] != str(pid) or fields[2] != ' '.join(command):
        raise ValueError('live process argv differs from the recorded QEMU command')
    sockets = subprocess.run(['sockstat', '-4l', '-P', 'tcp', '-p', str(port)],
                             capture_output=True, check=True, timeout=5)
    socket_lines = sockets.stdout.decode('utf-8', 'strict').splitlines()
    if not socket_lines or socket_lines[0].split()[:5] != ['USER', 'COMMAND', 'PID', 'FD', 'PROTO']:
        raise ValueError('sockstat output has an unexpected column layout')
    rows = []
    for line in socket_lines[1:]:
        row = line.split()
        # FreeBSD sockstat columns are USER COMMAND PID FD PROTO LOCAL FOREIGN.
        # COMMAND is sometimes truncated in this output; PID and procstat argv
        # provide the identity binding, while this row establishes the socket.
        if len(row) >= 7 and row[2] == str(pid) and row[4] == 'tcp4' and row[5] == f'127.0.0.1:{port}':
            rows.append(row)
    if len(rows) != 1 or not rows[0][1].lower().startswith('qemu'):
        raise ValueError('loopback SSH forward is not uniquely owned by the recorded QEMU process')
    started = subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)], capture_output=True,
                             check=True, timeout=5).stdout.decode('utf-8', 'strict').strip()
    if not started:
        raise ValueError('ps returned no process start-time observation')
    return (hashlib.sha256(proc.stdout).hexdigest(), hashlib.sha256(sockets.stdout).hexdigest(), started)


def exclusive_write(path: Path, data: bytes, mode: int = 0o600) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, 'O_NOFOLLOW'):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, mode)
    try:
        with os.fdopen(fd, 'wb', closefd=True) as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True, help='prepared Linux CP directory under /usr/obj')
    parser.add_argument('--port', type=int, required=True, help='QEMU SSH forward port')
    args = parser.parse_args(argv)
    work = Path(os.path.abspath(args.work))
    if not work.is_relative_to('/usr/obj') or not 1024 <= args.port <= 65535:
        parser.error('a /usr/obj workdir and unprivileged SSH port are required')
    serial_path = work / 'serial.log'
    inputs_path = work / 'inputs.json'
    user_data_path = work / 'seed' / 'user-data'
    seed_path = work / 'seed.iso'
    launch_path = work / 'run-command.json'
    known_hosts = work / 'known_hosts'
    receipt_path = work / 'host-key-pin.json'
    if (work.is_symlink() or any(parent.is_symlink() for parent in work.parents
            if parent == Path('/usr/obj') or parent.is_relative_to('/usr/obj')) or
            not work.is_dir() or work.stat().st_uid != os.getuid()
            or stat.S_IMODE(work.stat().st_mode) != 0o700):
        parser.error('workdir must be an owned private 0700 directory')
    required_files = (serial_path, inputs_path, user_data_path, seed_path, launch_path)
    if (seed_path.parent.is_symlink() or not seed_path.parent.is_dir() or
            any(path.is_symlink() or not path.is_file() for path in required_files) or
            known_hosts.exists() or known_hosts.is_symlink() or receipt_path.exists() or receipt_path.is_symlink()):
        parser.error('required launch evidence missing or symlinked, or existing pin would be replaced')
    try:
        serial_raw = serial_path.read_bytes()
        inputs_raw = inputs_path.read_bytes()
        user_data_raw = user_data_path.read_bytes()
        seed_raw = seed_path.read_bytes()
        launch_raw = launch_path.read_bytes()
        inputs, emitter_sha = verify_emitter(inputs_raw, user_data_raw, work)
        if verify_seed_contents(seed_path, user_data_path.parent) != hashlib.sha256(seed_raw).hexdigest():
            raise ValueError('seed ISO changed during verification')
        launch, launch_sha = verify_launch(inputs, inputs_raw, seed_raw, launch_raw, work, args.port)
        os.kill(launch['qemu_pid'], 0)
        procstat_sha, sockstat_sha, process_start = verify_live_qemu(launch, args.port)
        scan = subprocess.run(['ssh-keyscan', '-T', '5', '-p', str(args.port), '-t', 'ed25519', '127.0.0.1'],
                              capture_output=True, check=True, timeout=10)
        # Re-sample process, listener and start time after keyscan so evidence
        # describes the same observable host state on both sides of the probe.
        procstat_sha_after, sockstat_sha_after, process_start_after = verify_live_qemu(launch, args.port)
        if (procstat_sha_after, sockstat_sha_after, process_start_after) != (procstat_sha, sockstat_sha, process_start):
            raise ValueError('QEMU process or forwarded listener changed during host-key capture')
        kind, encoded, expected_blob = compare_keys(serial_raw, scan.stdout, args.port)
        expected_fields = inputs['hostkey_public'].split()
        if kind != expected_fields[0] or encoded != expected_fields[1]:
            raise ValueError('presented key does not match the unique key pinned into the seed')
        host = f'[127.0.0.1]:{args.port} {kind} {encoded}\n'.encode('ascii')
        exclusive_write(known_hosts, host)
        receipt = {
            'result': 'HOST_KEY_PINNED',
            'scope': 'Host-local observations: seeded key pair matches the prepared pin and serial/keyscan; procstat and sockstat sampled the recorded PID argv and loopback listener. Not atomic PID continuity, guest attestation, or verified boot.',
            'host': f'127.0.0.1:{args.port}',
            'key_type': kind,
            'key_blob_sha256': hashlib.sha256(expected_blob).hexdigest(),
            'serial_sha256': hashlib.sha256(serial_raw).hexdigest(),
            'keyscan_sha256': hashlib.sha256(scan.stdout).hexdigest(),
            'known_hosts_sha256': hashlib.sha256(host).hexdigest(),
            'inputs_sha256': hashlib.sha256(inputs_raw).hexdigest(),
            'hostkey_emit_sha256': emitter_sha,
            'seed_iso_sha256': hashlib.sha256(seed_raw).hexdigest(),
            'run_command_sha256': launch_sha,
            'qemu_pid': launch['qemu_pid'],
            'process_start_observation': process_start,
            'procstat_sha256': procstat_sha,
            'sockstat_sha256': sockstat_sha,
        }
        try:
            exclusive_write(receipt_path, (json.dumps(receipt, indent=2) + '\n').encode())
        except BaseException:
            # Keep a failed capture from leaving an apparently usable pin.
            try:
                known_hosts.unlink()
            except OSError:
                pass
            raise
        print(json.dumps(receipt, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as error:
        print(json.dumps({'result': 'FAIL_CLOSED', 'error': type(error).__name__}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
