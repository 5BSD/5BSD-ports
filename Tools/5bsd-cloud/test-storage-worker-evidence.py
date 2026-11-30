#!/usr/bin/env python3.12
"""Check canceled-operation worker detection and the generated preflight guard."""
import argparse
import ast
import hashlib
import json
import os
import shlex
from pathlib import Path
import subprocess
from lab_evidence import storage_workers

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new evidence directory under /usr/obj required')
w.mkdir(mode=0o700)
source = Path(__file__).with_name('check-cri-sandbox-lab.py')
# The initial script assignment chains replace calls around its literal.
tree = ast.parse(source.read_bytes())
node = next(n.value for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'script' for t in n.targets))
while isinstance(node, ast.Call):
    node = node.func.value
script = ast.literal_eval(node)
guard = next(line for line in script.splitlines() if line.startswith("awk '{") and "processes-before.txt" in line)
report = {'result': 'RUNNING', 'runner_sha256': hashlib.sha256(source.read_bytes()).hexdigest(), 'cases': []}
try:
    ordinary = '0 0 [kernel]\n1 0 /sbin/init\n2464 2463 /usr/local/bin/crio\n'
    fixtures = [('idle', ordinary, 0), ('active-extract', ordinary + '3023 2464 storage-untar / /proc/self/fd/4 (crio)\n', 1),
                ('apply-layer', ordinary + '3024 2464 storage-applyLayer /storage\n', 1),
                ('archive', ordinary + '3025 2464 storage-tar /storage\n', 1),
                ('absolute-executable', ordinary + '3026 2464 /tmp/storage-untar /storage\n', 1),
                ('observer-not-worker', ordinary + '3027 1 grep storage-untar\n', 0)]
    for name, data, count in fixtures:
        assert len(storage_workers(data)) == count
        (w / 'processes-before.txt').write_text(data)
        command = guard.replace('GUEST/processes-before.txt', 'processes-before.txt')
        result = subprocess.run(['sh', '-c', command], cwd=w, capture_output=True, text=True, timeout=10)
        assert (result.returncode == 0) == (count == 0), (name, result.stderr)
        report['cases'].append(name)
    for name, data in [('empty', ''), ('bad-row', 'not ps output'), ('duplicate-pid', ordinary + '1 0 storage-untar /\n')]:
        try:
            storage_workers(data)
        except ValueError:
            pass
        else:
            raise AssertionError(name + ' was accepted')
        report['cases'].append('reject-' + name)
    ps_command = next(line for line in script.splitlines() if line.startswith('ps -axo ') and 'processes-before.txt' in line).split(' > ')[0]
    live = subprocess.run(shlex.split(ps_command), capture_output=True, text=True, check=True, timeout=15)
    storage_workers(live.stdout)
    assert any(line.split()[0] == str(os.getpid()) for line in live.stdout.splitlines())
    report['cases'].append('actual-host-ps-output-parses-and-includes-observer')
    report['result'] = 'PASS'
except Exception as error:
    report.update(result='FAIL', error=str(error))
(w / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
raise SystemExit(report['result'] != 'PASS')
