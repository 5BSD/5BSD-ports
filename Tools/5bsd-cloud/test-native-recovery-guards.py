#!/usr/bin/env python3.12
"""Regression-test the actual recovery runner's shell stop assertions."""
import argparse
import ast
import hashlib
import json
import subprocess
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--runner', type=Path, required=True)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new /usr/obj work directory required')
w.mkdir()
source = a.runner.read_text()
constants = [x.value for x in ast.walk(ast.parse(source)) if isinstance(x, ast.Constant) and isinstance(x.value, str)]
block = next(x for x in constants if '\nif kill -0 "$supervisor"' in x)
block = block[block.index('if kill -0 "$supervisor"'):block.index('printf "STOPPED')]
assert '! kill -0' not in block
block = block.replace('/usr/sbin/service "$name" status', 'service "$name" status')
cases = [('supervisor_alive', '111', 1), ('child_alive', '222', 1), ('service_alive', '', 0), ('all_stopped', '', 1)]
results = []
for label, alive, service_exit in cases:
    stub = 'set -eu\nsupervisor=111\nchild=222\nname=fixture\nkill() { test "$2" = "' + alive + '"; }\nservice() { return ' + str(service_exit) + '; }\n'
    run = subprocess.run(['sh', '-s'], input=stub + block, text=True, capture_output=True)
    expected = 0 if label == 'all_stopped' else 1
    assert run.returncode == expected, label + ': incorrect assertion result'
    results.append({'case': label, 'exit': run.returncode})
r = {'result': 'PASS', 'scope': 'Actual shell assertion block with simulated process/service states; not live service qualification', 'runner_sha256': hashlib.sha256(source.encode()).hexdigest(), 'cases': results}
(w / 'result.json').write_text(json.dumps(r, indent=2) + '\n')
print(json.dumps(r, indent=2))
