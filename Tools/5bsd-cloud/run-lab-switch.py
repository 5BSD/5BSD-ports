#!/usr/bin/env python3.12
"""Run an isolated user-owned Ethernet switch for the multi-VM QEMU lab."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--ports', type=int, default=8)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj') or not 4 <= a.ports <= 16:
    p.error('new /usr/obj work directory and 4..16 switch ports required')
exe = shutil.which('vde_switch')
if not exe:
    p.error('vde_switch is required')
os.umask(0o077)
w.mkdir(mode=0o700)
rc = w / 'empty.rc'
rc.write_text('')
command = [exe, '--nostdin', '--numports', str(a.ports), '--sock', str(w / 'switch'),
           '--mode', '0600', '--dirmode', '0700', '--mgmt', str(w / 'management'),
           '--mgmtmode', '0600', '--rcfile', str(rc)]
with (w / 'switch.log').open('w') as log:
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    report = {'result': 'RUNNING', 'pid': proc.pid, 'command': command,
              'scope': 'Private Ethernet transport only; no TAP, host bridge, routing, NAT or Kubernetes acceptance'}
    (w / 'launch.json').write_text(json.dumps(report, indent=2) + '\n')
    try:
        code = proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        code = proc.wait()
    report.update(result='EXITED', exit_code=code)
    (w / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
raise SystemExit(code)
