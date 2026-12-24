#!/usr/bin/env python3.12
"""Recheck public CRI fixture manifests without pulling layers or credentials."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--inventory', type=Path, required=True)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new evidence directory under /usr/obj required')
data = a.inventory.read_bytes()
inventory = json.loads(data)
if inventory.get('config_integrity_result') != 'PASS':
    p.error('verified config inventory required')
w.mkdir(mode=0o700)
report = {'result': 'RUNNING', 'scope': 'public manifest identity observation; no layer pull or signature qualification',
          'inventory_sha256': hashlib.sha256(data).hexdigest(), 'images': {}}
def save():
    (w/'result.json').write_text(json.dumps(report, indent=2)+'\n')
def check(item):
    index, (reference, expected) = item
    command = ['skopeo', '--command-timeout', '90s', 'inspect', '--no-creds', '--raw', 'docker://'+reference]
    result = {'command': command, 'expected_sha256': expected['raw_sha256']}
    try:
        proc = subprocess.run(command, capture_output=True, timeout=100)
        (w/f'{index}.manifest.json').write_bytes(proc.stdout)
        (w/f'{index}.stderr').write_bytes(proc.stderr)
        result.update(exit=proc.returncode, actual_sha256=hashlib.sha256(proc.stdout).hexdigest())
        result['result'] = 'PASS' if proc.returncode == 0 and result['actual_sha256'] == result['expected_sha256'] else 'FAIL'
    except subprocess.TimeoutExpired as error:
        (w/f'{index}.manifest.json').write_bytes(error.stdout or b'')
        (w/f'{index}.stderr').write_bytes(error.stderr or b'')
        result.update(result='FAIL', error='manifest observation timed out')
    return reference, result
save()
try:
    with ThreadPoolExecutor(max_workers=3) as pool:
        for reference, result in pool.map(check, enumerate(inventory['images'].items())):
            report['images'][reference] = result
            save()
    report['result'] = 'PASS' if report['images'] and all(x['result'] == 'PASS' for x in report['images'].values()) else 'FAIL'
except Exception as error:
    report.update(result='FAIL', error=str(error))
save()
print(report['result'])
raise SystemExit(report['result'] != 'PASS')
