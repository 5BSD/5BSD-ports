#!/usr/bin/env python3.12
"""Exercise pinned, read-only worker snapshot launch validation offline."""
import contextlib
import hashlib
import io
import json
import os
import runpy
import socket
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

source = Path(__file__).with_name('run-worker.py')
results = []


def digest(data):
    return hashlib.sha256(data).hexdigest()


with tempfile.TemporaryDirectory(prefix='worker-snapshot-launch-', dir='/home/koryheard') as tmp:
    root = Path(tmp)
    work = root / 'evidence'
    work.mkdir(mode=0o700)
    image_bytes = b'fixture-image-bytes'
    inputs_bytes = b'{"fixture":true}\n'
    (work / 'guest.img').write_bytes(image_bytes)
    (work / 'inputs.json').write_bytes(inputs_bytes)
    receipt_path = root / 'export.json'
    receipt = {'schema': 1,
               'result': 'WORKER_IMAGE_BUILT_AND_EXPORTED_HASH_VERIFIED',
               'image': {'sha256': digest(image_bytes), 'guest_sha256': digest(image_bytes),
                         'guest_host_sha256_match': True, 'zstd_test': 'PASS',
                         'logical_bytes': len(image_bytes)},
               'inputs': {'inputs_sha256': digest(inputs_bytes)}}
    receipt_bytes = (json.dumps(receipt) + '\n').encode()
    receipt_path.write_bytes(receipt_bytes)
    receipt_pin = digest(receipt_bytes)
    switch = root / 'switch'
    switch.mkdir(mode=0o700)
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(str(switch / 'ctl'))
    (switch / 'ctl').chmod(0o600)
    def invoke(work_path=work, extra=(), mutate=None, launch=False):
        argv = [str(source), '--work', str(work_path), '--ssh-port', '25452',
                '--switch-socket', str(switch), '--node-id', '2', *extra]
        if not launch:
            argv.append('--print-command')
        output = io.StringIO()
        error = io.StringIO()
        runner = runpy.run_path
        observed = {}

        def fake_qemu_call(command, **kwargs):
            observed['command'] = command
            observed['kwargs'] = kwargs
            if '-add-fd' in command:
                fd = int(command[command.index('-add-fd') + 1].split('fd=', 1)[1].split(',', 1)[0])
                observed['image_fd_bytes'] = os.read(fd, len(image_bytes))
                os.lseek(fd, 0, os.SEEK_SET)
            return 0

        def patched_run(*args, **kwargs):
            if mutate is not None:
                mutate()
            return runner(*args, init_globals={'OBJECT_ROOT': root}, **kwargs)

        with patch.object(sys, 'argv', argv), \
             patch('shutil.which', return_value='/mock/qemu'), \
             patch('subprocess.call', side_effect=fake_qemu_call) as qemu_call, \
             patch.object(runpy, 'run_path', side_effect=patched_run), \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            try:
                runpy.run_path(str(source), run_name='__main__')
            except SystemExit as exc:
                code = 0 if exc.code is None else exc.code
            else:
                code = 0
        parsed = json.loads(output.getvalue()) if code == 0 and output.getvalue() else None
        return code, parsed, error.getvalue(), qemu_call, observed

    try:
        base_receipt_args = ['--snapshot', '--export-receipt', str(receipt_path),
                             '--export-receipt-sha256', receipt_pin]
        normal_code, normal, normal_err, _, _ = invoke(extra=[])
        snapshot_code, snapshot, snapshot_err, _, _ = invoke(extra=base_receipt_args)
        assert normal_code == snapshot_code == 0, (normal_code, snapshot_code, normal_err, snapshot_err)
        assert normal is not None and snapshot is not None, (normal_err, snapshot_err)
        normal_drive = normal['command'][normal['command'].index('-drive') + 1]
        snap_drive = snapshot['command'][snapshot['command'].index('-drive') + 1]
        assert normal_drive.endswith('format=raw,if=virtio')
        assert snap_drive.endswith('format=raw,if=virtio,snapshot=on')
        assert snapshot['command'][snapshot['command'].index('-monitor') + 1] == 'none'
        assert snapshot['export_binding'] == {'receipt_sha256': receipt_pin,
            'image_sha256': digest(image_bytes), 'inputs_sha256': digest(inputs_bytes),
            'logical_bytes': len(image_bytes)}
        assert not (work / 'serial.log').exists()
        assert not (work / 'run-command.json').exists()
        results.extend(['legacy writable command unchanged', 'snapshot drive and disabled monitor explicit',
                        'receipt, image and input hashes recorded in launch plan'])

        def expect_reject(name, extra, work_path=work, mutate=None):
            code, _, err, called, _ = invoke(work_path, extra, mutate)
            assert code != 0 and 'error:' in err, (name, code, err)
            assert not called.called, f'{name}: QEMU unexpectedly called'
            results.append(name)

        expect_reject('snapshot requires external receipt pin', ['--snapshot'])
        expect_reject('wrong external receipt pin', ['--snapshot', '--export-receipt',
                     str(receipt_path), '--export-receipt-sha256', '0' * 64])
        changed_receipt = dict(receipt)
        changed_receipt['build'] = {'hostname': 'replacement'}
        receipt_path.write_text(json.dumps(changed_receipt) + '\n')
        expect_reject('self-consistent receipt replacement refused', base_receipt_args)
        receipt_path.write_bytes(receipt_bytes)
        expect_reject('image digest mismatch', base_receipt_args,
                      mutate=lambda: (work / 'guest.img').write_bytes(b'tampered'))
        (work / 'guest.img').write_bytes(image_bytes)
        expect_reject('inputs digest mismatch', base_receipt_args,
                      mutate=lambda: (work / 'inputs.json').write_bytes(b'{}\n'))
        (work / 'inputs.json').write_bytes(inputs_bytes)
        expect_reject('symlinked image refused', base_receipt_args,
                      mutate=lambda: ((work / 'guest.img').unlink(), (work / 'guest.img').symlink_to(root / 'elsewhere')))
        (work / 'guest.img').unlink()
        (work / 'guest.img').write_bytes(image_bytes)
        expect_reject('dangling evidence symlink refused', base_receipt_args,
                      mutate=lambda: (work / 'serial.log').symlink_to(root / 'missing'))
        (work / 'serial.log').unlink()
        linked_work = root / 'linked-work'
        linked_work.symlink_to(work, target_is_directory=True)
        expect_reject('worker directory symlink refused', base_receipt_args, work_path=linked_work)
        expect_reject('worker parent traversal refused', base_receipt_args,
                      work_path=root / 'else' / '..' / 'evidence')
        expect_reject('switch control symlink refused', ['--snapshot', *base_receipt_args[1:]],
                      mutate=lambda: ((switch / 'ctl').unlink(), (switch / 'ctl').symlink_to(root / 'elsewhere')))
        (switch / 'ctl').unlink()
        sock.close()
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(switch / 'ctl'))
        (switch / 'ctl').chmod(0o600)
        (work / 'qemu.log').symlink_to(root / 'missing-qemu-log')
        expect_reject('QEMU log symlink refused', base_receipt_args)
        (work / 'qemu.log').unlink()

        launch_code, _, launch_error, qemu_call, observed = invoke(extra=base_receipt_args, launch=True)
        assert launch_code == 0 and not launch_error
        assert qemu_call.called
        command = qemu_call.call_args.args[0]
        assert command[command.index('-monitor') + 1] == 'none'
        drive = command[command.index('-drive') + 1]
        assert drive == 'file=/dev/fdset/0,format=raw,if=virtio,snapshot=on'
        assert '-add-fd' in command
        assert int(command[command.index('-add-fd') + 1].split('fd=', 1)[1].split(',', 1)[0]) in qemu_call.call_args.kwargs['pass_fds']
        assert observed['image_fd_bytes'] == image_bytes
        run_record = json.loads((work / 'run-command.json').read_text())
        assert run_record['export_binding']['receipt_sha256'] == receipt_pin
        assert (work / 'qemu.log').exists()
        results.append('actual launcher branch records binding and uses no monitor')
    finally:
        sock.close()

print(json.dumps({'result': 'PASS', 'cases': results,
                  'scope': 'Launcher receipt/hash validation and command wiring; no VM launched'}, indent=2))
