#!/usr/bin/env python3.12
"""Probe QEMU's snapshot fdset block open without constructing a VM."""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile

qemu = shutil.which('qemu-system-x86_64')
if qemu is None:
    raise SystemExit('qemu-system-x86_64 is required')

with tempfile.TemporaryDirectory(prefix='qemu-fdset-snapshot-', dir='/tmp') as tmp:
    image = Path(tmp) / 'probe.raw'
    image.write_bytes(b'\0' * 4096)
    fd = os.open(image, os.O_RDONLY)
    command = [qemu, '-machine', 'none', '-nodefaults', '-display', 'none',
               '-monitor', 'none', '-qmp', 'stdio', '-add-fd', f'fd={fd},set=0',
               '-drive', 'file=/dev/fdset/0,format=raw,if=none,snapshot=on']
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, pass_fds=(fd,))
    os.close(fd)
    def readline_timeout(stream, timeout=10):
        ready, _, _ = select.select([stream], [], [], timeout)
        if not ready:
            process.kill()
            process.communicate(timeout=timeout)
            raise SystemExit('QEMU QMP response timed out')
        return stream.readline()

    greeting = readline_timeout(process.stdout)
    if '"QMP"' not in greeting:
        process.kill()
        raise SystemExit(f'QMP did not start: {greeting!r}')
    process.stdin.write('{"execute":"qmp_capabilities"}\n')
    process.stdin.flush()
    capabilities = readline_timeout(process.stdout)
    if '"return"' not in capabilities:
        process.kill()
        raise SystemExit(f'QMP capability handshake failed: {capabilities!r}')
    process.stdin.write('{"execute":"quit"}\n')
    process.stdin.flush()
    _, stderr = process.communicate(timeout=10)
    if process.returncode != 0:
        raise SystemExit(f'QEMU block-open probe failed: {stderr}')

print(json.dumps({'result': 'PASS',
                  'probe': 'QEMU machine=none opened O_RDONLY inherited fdset raw image with snapshot=on',
                  'guest_vm_constructed': False, 'exit_code': process.returncode}, indent=2))
