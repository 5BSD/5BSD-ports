#!/usr/bin/env python3.12
"""Run a disposable OCI fixture and require guest success markers."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--timeout', type=int, default=180)
a = p.parse_args()
work = a.work.resolve()
if not work.is_relative_to('/usr/obj') or not (work / 'inputs.json').is_file():
    p.error('expected a built OCI fixture under /usr/obj')
if a.timeout <= 0:
    p.error('timeout must be positive')
qemu = shutil.which('qemu-system-x86_64')
if not qemu:
    p.error('qemu-system-x86_64 is required')
serial = work / 'serial-run.log'
result = work / 'result.json'
if serial.exists() or result.exists():
    p.error('run outputs already exist; build a new fixture to preserve evidence')
cmd = [qemu, '-accel', 'tcg', '-machine', 'q35', '-cpu', 'max',
       '-m', '2048', '-smp', '2', '-display', 'none', '-monitor', 'none',
       '-serial', 'file:' + str(serial), '-drive',
       f'file={work}/guest.img,format=raw,if=virtio', '-snapshot',
       '-nic', 'none', '-no-reboot']
def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()
record = {'command': cmd, 'guest_cpus': 2, 'guest_memory_mib': 2048,
          'scope': 'OCI smoke only; no Kubernetes or capability-plane acceptance',
          'image_sha256': digest(work / 'guest.img'),
          'inputs_sha256': digest(work / 'inputs.json'),
          'timeout': a.timeout, 'forced_termination': False}
start = time.monotonic()
with (work / 'qemu-run.log').open('wb') as output:
    try:
        run = subprocess.run(cmd, stdout=output, stderr=subprocess.STDOUT,
                             timeout=a.timeout)
        record['qemu_exit'] = run.returncode
    except subprocess.TimeoutExpired:
        record.update(forced_termination=True, qemu_exit=None)
log = serial.read_text(errors='replace') if serial.exists() else ''
markers = ['OCI_SMOKE_PASS native', 'OCI_SMOKE_PASS linux',
           'OCI_SMOKE_PASS nested', 'OCI_SMOKE_PASS child', 'OCI_ROLLBACK_PASS 1',
           'OCI_ROLLBACK_PASS 2', 'OCI_ROLLBACK_PASS 3',
           'OCI_SMOKE_COMPLETE', 'OCI_GUEST_EXIT 0']
record['missing_markers'] = [m for m in markers if m not in log.splitlines()]
record['elapsed_seconds'] = round(time.monotonic() - start, 3)
record['result'] = 'PASS' if (record['qemu_exit'] == 0 and
    not record['forced_termination'] and not record['missing_markers']) else 'FAIL'
record['serial_sha256'] = digest(serial) if serial.exists() else None
result.write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps(record, indent=2))
sys.exit(0 if record['result'] == 'PASS' else 1)
