#!/usr/bin/env python3.12
"""Offline regression tests for serial-to-SSH host-key pinning."""
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import time
import os
import subprocess
from unittest.mock import patch

source = Path(__file__).with_name('capture-linux-control-plane-host-key.py')
spec = importlib.util.spec_from_file_location('capture_linux_host_key', source)
mod = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(mod)
real_subprocess_run = subprocess.run

key_temp = tempfile.TemporaryDirectory(prefix='host-key-test-key-')
key_dir = Path(key_temp.name)
subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'disposable-cp',
                '-f', str(key_dir / 'host')], check=True, capture_output=True)
private_key = (key_dir / 'host').read_text()
host_public = (key_dir / 'host.pub').read_text().strip()
kind, encoded = host_public.split()[:2]
blob = base64.b64decode(encoded)
line = host_public + '\n'
serial = b'boot log\r\nLINUX_CP_HOSTKEY_BEGIN\r\n' + line.encode() + b'LINUX_CP_HOSTKEY_END\r\n'
scan = ('# 127.0.0.1:22 SSH-2.0-OpenSSH\n[127.0.0.1]:25452 ssh-ed25519 ' + encoded + '\n').encode()

assert mod.compare_keys(serial, scan, 25452) == ('ssh-ed25519', encoded, blob)
checks = ['matching serial and keyscan identities']

for bad in (
    b'no host key markers\n',
    serial + serial,
    b'LINUX_CP_HOSTKEY_BEGIN\n' + line.encode() + b'noise\nLINUX_CP_HOSTKEY_END\n',
    b'LINUX_CP_HOSTKEY_BEGIN\nssh-rsa ' + encoded.encode() + b'\nLINUX_CP_HOSTKEY_END\n',
    b'LINUX_CP_HOSTKEY_BEGIN\nssh-ed25519 !!!\nLINUX_CP_HOSTKEY_END\n',
):
    try:
        mod.serial_key(bad)
    except (ValueError, UnicodeError):
        pass
    else:
        raise AssertionError('malformed serial key accepted')
checks.append('missing, duplicate, malformed, and ambiguous serial evidence rejected')

wrong_key = base64.b64encode(blob[:-1] + bytes([blob[-1] ^ 1])).decode()
for bad_scan, port in (
    (scan, 25453),
    (('[127.0.0.1]:25452 ssh-ed25519 ' + wrong_key + '\n').encode(), 25452),
    (scan + scan.splitlines()[-1] + b'\n', 25452),
    (b'[192.0.2.1]:25452 ssh-ed25519 ' + encoded.encode() + b'\n', 25452),
):
    try:
        mod.compare_keys(serial, bad_scan, port)
    except ValueError:
        pass
    else:
        raise AssertionError('unmatched or ambiguous keyscan accepted')
checks.append('wrong port, key mismatch, duplicate keys, and foreign host rejected')

emitter = mod.EXPECTED_EMITTER
inputs = {'hostkey_serial_marker': 'LINUX_CP_HOSTKEY_BEGIN/END',
          'hostkey_emit_sha256': hashlib.sha256(emitter.encode()).hexdigest(),
          'hostkey_public': host_public,
          'hostkey_public_sha256': hashlib.sha256(host_public.encode()).hexdigest(),
          'seed_iso_sha256': hashlib.sha256(b'seed-iso').hexdigest()}
def cloud_data(command=emitter, public=host_public, private=private_key, include_private=True):
    config = {'runcmd': [['bash', '-c', command]], 'write_files': []}
    if include_private:
        config['write_files'].append({'path': '/etc/ssh/ssh_host_ed25519_key', 'permissions': '0600', 'content': private})
    config['write_files'].append({'path': '/etc/ssh/ssh_host_ed25519_key.pub', 'permissions': '0644', 'content': public + '\n'})
    return '#cloud-config\n' + json.dumps(config) + '\n'
user_data = cloud_data()
with tempfile.TemporaryDirectory() as temp:
    assert mod.verify_emitter(json.dumps(inputs).encode(), user_data.encode(), Path(temp))[1] == inputs['hostkey_emit_sha256']
checks.append('prepared inputs bind the first-boot host-key emitter')
for bad_inputs, bad_user_data in (
    ({**inputs, 'hostkey_emit_sha256': '0' * 64}, user_data),
    ({**inputs, 'hostkey_serial_marker': 'wrong'}, user_data),
    (inputs, cloud_data('echo unrelated')),
    (inputs, '#cloud-config\n' + json.dumps({'runcmd': 'not-a-list', 'write_files': []}) + '\n'),
    (inputs, '#cloud-config\n' + json.dumps({'runcmd': [None], 'write_files': []}) + '\n'),
    ({'hostkey_serial_marker': 'LINUX_CP_HOSTKEY_BEGIN/END',
      'hostkey_emit_sha256': hashlib.sha256((emitter + '; echo forged').encode()).hexdigest(),
      'hostkey_public': host_public, 'hostkey_public_sha256': hashlib.sha256(host_public.encode()).hexdigest()},
     cloud_data(emitter + '; echo forged')),
):
    try:
        with tempfile.TemporaryDirectory() as temp:
            mod.verify_emitter(json.dumps(bad_inputs).encode(), bad_user_data.encode(), Path(temp))
    except (ValueError, TypeError, KeyError):
        pass
    else:
        raise AssertionError('unbound or malformed prepared emitter accepted')
checks.append('tampered receipt, missing emitter, and malformed cloud-init rejected')
for bad_data in (cloud_data(include_private=False),
                 '#cloud-config\n' + json.dumps({'runcmd': [['bash', '-c', emitter]], 'write_files': [
                     {'path': '/etc/ssh/ssh_host_ed25519_key', 'permissions': '0600', 'content': private_key},
                     {'path': '/etc/ssh/ssh_host_ed25519_key', 'permissions': '0600', 'content': private_key},
                     {'path': '/etc/ssh/ssh_host_ed25519_key.pub', 'permissions': '0644', 'content': host_public + '\n'}]}) + '\n',
                 cloud_data(public='ssh-ed25519 ' + wrong_key + ' forged')):
    try:
        with tempfile.TemporaryDirectory() as temp:
            mod.verify_emitter(json.dumps(inputs).encode(), bad_data.encode(), Path(temp))
    except (ValueError, TypeError, KeyError, subprocess.CalledProcessError):
        pass
    else:
        raise AssertionError('seed host key pair mismatch accepted')
checks.append('missing, duplicate, or mismatched private/public seeded key pair rejected')

with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    (work / 'serial.log').write_bytes(serial)
    started_at_ns = time.time_ns() - 1_000_000
    seed_raw = b'seed-iso'
    launch = {'status': 'RUNNING', 'qemu_pid': 4242, 'started_at_ns': started_at_ns, 'ssh_port': 25452, 'serial_path': str(work / 'serial.log'),
      'seed_iso_sha256': hashlib.sha256(seed_raw).hexdigest(),
      'inputs_sha256': hashlib.sha256(json.dumps(inputs).encode()).hexdigest(),
      'command': ['/usr/bin/qemu-system-x86_64', '-drive', f'file={work}/guest.qcow2,format=qcow2,if=virtio',
        '-drive', f'file={work}/seed.iso,format=raw,media=cdrom,readonly=on', '-netdev',
        'user,id=nat,hostfwd=tcp:127.0.0.1:25452-:22', '-serial', f'file:{work}/serial.log']}
    inputs_raw = json.dumps(inputs).encode()
    launch['inputs_sha256'] = hashlib.sha256(inputs_raw).hexdigest()
    launch_raw = json.dumps(launch).encode()
    assert mod.verify_launch(inputs, inputs_raw, seed_raw, launch_raw, work, 25452)[0]['qemu_pid'] == 4242
    checks.append('QEMU launch binds exact seed, serial path, and loopback SSH forward')
    for changed in (
        {**launch, 'ssh_port': 25453},
        {**launch, 'serial_path': str(work / 'other.log')},
        {**launch, 'seed_iso_sha256': '0' * 64},
        {**launch, 'inputs_sha256': '0' * 64},
        {**launch, 'command': launch['command'][:-3] + [f'file:{work}/other.log']},
        {**launch, 'command': [*launch['command'][:6], 'user,id=nat,hostfwd=tcp:127.0.0.1:25453-:22', *launch['command'][7:]]},
    ):
        try:
            mod.verify_launch(inputs, inputs_raw, seed_raw, json.dumps(changed).encode(), work, 25452)
        except (ValueError, TypeError):
            pass
        else:
            raise AssertionError('mismatched launch evidence accepted')
    try:
        mod.verify_launch(inputs, inputs_raw, b'changed-seed', launch_raw, work, 25452)
    except ValueError:
        pass
    else:
        raise AssertionError('modified seed ISO accepted')
    os.utime(work / 'serial.log', ns=(started_at_ns - 1, started_at_ns - 1))
    try:
        mod.verify_launch(inputs, inputs_raw, seed_raw, launch_raw, work, 25452)
    except ValueError:
        pass
    else:
        raise AssertionError('stale serial output accepted')
checks.append('stale serial output rejected')

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    seed_dir = root / 'seed'; seed_dir.mkdir()
    for name, content in (('user-data', user_data), ('meta-data', 'instance-id: test\n'),
                          ('network-config', '{"version":2}\n')):
        (seed_dir / name).write_text(content)
    iso = root / 'seed.iso'
    subprocess.run(['makefs', '-t', 'cd9660', '-o', 'rockridge,label=cidata', str(iso), str(seed_dir)],
                   check=True, capture_output=True)
    assert mod.verify_seed_contents(iso, seed_dir) == hashlib.sha256(iso.read_bytes()).hexdigest()
checks.append('actual makefs ISO members match the prepared cloud-init seed')
checks.append('seed mutation and stale/wrong launch bindings rejected')

with tempfile.TemporaryDirectory() as temp:
    target = Path(temp) / 'known_hosts'
    output = f'[127.0.0.1]:25452 ssh-ed25519 {encoded}\n'.encode()
    mod.exclusive_write(target, output)
    assert target.read_bytes() == output
    assert target.stat().st_mode & 0o777 == 0o600
    try:
        mod.exclusive_write(target, b'overwrite')
    except FileExistsError:
        pass
    else:
        raise AssertionError('existing host-key pin was overwritten')
checks.append('known_hosts is private and write-once')

# Exercise the complete capture CLI against a private /usr/obj fixture. External
# process/network boundaries are mocked; no QEMU or SSH command is launched.
obj_test_root = Path('/usr/obj/5BSD-kubernetes-upstream')
if obj_test_root.is_dir() and os.access(obj_test_root, os.W_OK):
    with tempfile.TemporaryDirectory(prefix='host-key-cli-test-', dir=obj_test_root) as temp:
        work = Path(temp) / 'cp'
        work.mkdir(mode=0o700)
        (work / 'seed').mkdir()
        (work / 'seed/user-data').write_text(user_data)
        (work / 'seed/meta-data').write_text('instance-id: test\n')
        (work / 'seed/network-config').write_text('{"version":2}\n')
        (work / 'seed.iso').write_bytes(b'seed-iso')
        (work / 'guest.qcow2').write_bytes(b'disk-placeholder')
        inputs_raw = json.dumps(inputs).encode()
        (work / 'inputs.json').write_bytes(inputs_raw)
        (work / 'serial.log').write_bytes(serial)
        started = time.time_ns() - 1_000_000
        command = ['/usr/bin/qemu-system-x86_64', '-drive',
          f'file={work}/guest.qcow2,format=qcow2,if=virtio', '-drive',
          f'file={work}/seed.iso,format=raw,media=cdrom,readonly=on', '-netdev',
          'user,id=nat,hostfwd=tcp:127.0.0.1:25452-:22', '-serial', f'file:{work}/serial.log']
        launch = {'command': command, 'status': 'RUNNING', 'qemu_pid': 4242, 'started_at_ns': started,
          'ssh_port': 25452, 'serial_path': str(work / 'serial.log'),
          'seed_iso_sha256': hashlib.sha256(b'seed-iso').hexdigest(),
          'inputs_sha256': hashlib.sha256(inputs_raw).hexdigest()}
        (work / 'run-command.json').write_text(json.dumps(launch))
        real_scan = subprocess.CompletedProcess(['ssh-keyscan'], 0, scan, b'')
        live_args = ' '.join(command)
        def fake_run(argv, **kwargs):
            if argv[0] == 'ssh-keygen': return real_subprocess_run(argv, **kwargs)
            if argv[0] == 'procstat':
                return subprocess.CompletedProcess(argv, 0, f'PID COMM ARGS\n4242 qemu-system-x86_64 {live_args}\n'.encode(), b'')
            if argv[0] == 'sockstat':
                return subprocess.CompletedProcess(argv, 0, b'USER COMMAND PID FD PROTO LOCAL ADDRESS FOREIGN ADDRESS\nme qemu-syste 4242 12 tcp4 127.0.0.1:25452 *:*\n', b'')
            if argv[0] == 'ps': return subprocess.CompletedProcess(argv, 0, b'Thu Dec  3 12:00:00 2026\n', b'')
            if argv[0] == 'ssh-keyscan':
                return real_scan
            if argv[0] == 'bsdtar':
                if argv[1] == '-tf':
                    return subprocess.CompletedProcess(argv, 0, b'meta-data\nnetwork-config\nuser-data\n', b'')
                return subprocess.CompletedProcess(argv, 0, (work / 'seed' / argv[3]).read_bytes(), b'')
            raise AssertionError(argv)
        cli_args = ['--work', str(work), '--port', '25452']
        with patch.object(mod.os, 'kill'), patch.object(mod.subprocess, 'run', side_effect=fake_run):
            assert mod.main(cli_args) == 0
        assert (work / 'known_hosts').read_bytes().decode().startswith('[127.0.0.1]:25452 ssh-ed25519 ')
        checks.append('full CLI pins only the seed-bound live QEMU forwarded key')
        symlink_work = Path(temp) / 'work-link'
        symlink_work.symlink_to(work, target_is_directory=True)
        try:
            mod.main(['--work', str(symlink_work), '--port', '25452'])
        except SystemExit as error:
            assert error.code == 2
        else:
            raise AssertionError('full CLI accepted a symlink workdir')
        checks.append('full CLI rejects symlinked workdir before evidence reads')
        try:
            mod.main(cli_args)
        except SystemExit as error:
            assert error.code == 2
        else:
            raise AssertionError('full CLI accepted overwrite of existing pin')
        checks.append('full CLI refuses a second capture over existing pin')

    def cli_failure(mutator, *, dead=False, process_output=None, socket_output=None, process_start_outputs=None):
        with tempfile.TemporaryDirectory(prefix='host-key-cli-negative-', dir=obj_test_root) as temp:
            work = Path(temp) / 'cp'; work.mkdir(mode=0o700); (work / 'seed').mkdir()
            (work / 'seed/user-data').write_text(user_data)
            (work / 'seed/meta-data').write_text('instance-id: test\n')
            (work / 'seed/network-config').write_text('{"version":2}\n')
            (work / 'seed.iso').write_bytes(b'seed-iso'); (work / 'guest.qcow2').write_bytes(b'disk')
            raw = json.dumps(inputs).encode(); (work / 'inputs.json').write_bytes(raw)
            (work / 'serial.log').write_bytes(serial)
            started = time.time_ns() - 1_000_000
            cmd = ['/usr/bin/qemu-system-x86_64', '-drive', f'file={work}/guest.qcow2,format=qcow2,if=virtio',
              '-drive', f'file={work}/seed.iso,format=raw,media=cdrom,readonly=on', '-netdev',
              'user,id=nat,hostfwd=tcp:127.0.0.1:25452-:22', '-serial', f'file:{work}/serial.log']
            record = {'command': cmd, 'status': 'RUNNING', 'qemu_pid': 4242, 'started_at_ns': started, 'ssh_port': 25452,
              'serial_path': str(work / 'serial.log'), 'seed_iso_sha256': hashlib.sha256(b'seed-iso').hexdigest(),
              'inputs_sha256': hashlib.sha256(raw).hexdigest()}
            mutator(work, record)
            (work / 'run-command.json').write_text(json.dumps(record))
            process_start_index = 0
            def fake(argv, **kwargs):
                nonlocal process_start_index
                if argv[0] == 'ssh-keygen': return real_subprocess_run(argv, **kwargs)
                if argv[0] == 'procstat': return subprocess.CompletedProcess(argv, 0, process_output or f'PID COMM ARGS\n4242 qemu-system-x86_64 {" ".join(cmd)}\n'.encode(), b'')
                if argv[0] == 'sockstat': return subprocess.CompletedProcess(argv, 0, socket_output or b'USER COMMAND PID FD PROTO LOCAL ADDRESS FOREIGN ADDRESS\nme qemu-syste 4242 12 tcp4 127.0.0.1:25452 *:*\n', b'')
                if argv[0] == 'ps':
                    values = process_start_outputs or [b'Thu Dec  3 12:00:00 2026\n']
                    value = values[min(process_start_index, len(values) - 1)]
                    process_start_index += 1
                    return subprocess.CompletedProcess(argv, 0, value, b'')
                if argv[0] == 'ssh-keyscan': return real_scan
                if argv[0] == 'bsdtar':
                    if argv[1] == '-tf': return subprocess.CompletedProcess(argv, 0, b'meta-data\nnetwork-config\nuser-data\n', b'')
                    return subprocess.CompletedProcess(argv, 0, (work / 'seed' / argv[3]).read_bytes(), b'')
                raise AssertionError(argv)
            with patch.object(mod.os, 'kill', side_effect=ProcessLookupError if dead else None), patch.object(mod.subprocess, 'run', side_effect=fake):
                assert mod.main(['--work', str(work), '--port', '25452']) == 1
            assert not (work / 'known_hosts').exists()
    cli_failure(lambda work, record: (work / 'seed.iso').write_bytes(b'changed'))
    cli_failure(lambda work, record: record.update(command=record['command'][:-3]+[f'file:{work}/old-serial.log']))
    cli_failure(lambda work, record: record['command'].__setitem__(record['command'].index('-netdev')+1,
      'user,id=nat,hostfwd=tcp:127.0.0.1:25453-:22'))
    cli_failure(lambda work, record: None,
      process_output=b'PID COMM ARGS\n4242 qemu-system-x86_64 /usr/bin/qemu -netdev hostfwd=tcp:127.0.0.1:9999-:22\n')
    cli_failure(lambda work, record: None,
      socket_output=b'USER COMMAND PID FD PROTO LOCAL ADDRESS FOREIGN ADDRESS\nme qemu-syste 9999 12 tcp4 127.0.0.1:25452 *:*\n')
    cli_failure(lambda work, record: None,
      socket_output=b'USER COMMAND PID FD PROTO LOCAL ADDRESS FOREIGN ADDRESS\nme qemu-syste 4242 12 tcp4 0.0.0.0:25452 *:*\n')
    cli_failure(lambda work, record: None,
      process_start_outputs=[b'Thu Dec  3 12:00:00 2026\n', b'Thu Dec  3 12:00:01 2026\n'])
    cli_failure(lambda work, record: None, dead=True)
    checks.append('full CLI rejects modified ISO, stale serial, forged argv, wrong listener owner/address, and dead PID')
else:
    checks.append('full CLI integration test deferred: writable /usr/obj test root unavailable')

(Path(__file__).with_name('host-key-test-result.json')).write_text(json.dumps({
    'result': 'PASS', 'checks': checks,
    'scope': 'Offline parser/pinning unit tests; no SSH host, VM, or Kubernetes API contacted.'
}, indent=2) + '\n')
print(json.dumps(checks))
