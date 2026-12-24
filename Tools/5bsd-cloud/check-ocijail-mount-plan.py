#!/usr/bin/env python3.12
"""Compile and run ocijail mount-planning tests without mounts or root operations."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--source', type=Path, required=True,
               help='freshly patched ocijail WRKSRC; headers must be in ../headers')
a = p.parse_args()
work, source = a.work.resolve(), a.source.resolve()
if work.exists() or not work.is_relative_to('/usr/obj'):
    p.error('use a new work directory under /usr/obj')
test = Path(__file__).with_name('ocijail-mount-plan-test.cpp')
inputs = [test, source / 'ocijail/mount.cpp', source / 'ocijail/main.h',
          source / 'ocijail/mount.h']
if not source.is_relative_to('/usr/obj') or not all(x.is_file() for x in inputs):
    p.error('source must be a patched ocijail source tree under /usr/obj')
headers = source.parent / 'headers'
work.mkdir(mode=0o700)
record = {'result': 'RUNNING', 'scope': 'unprivileged mount planner tests; no mounts or jails',
          'inputs_sha256': {str(x): hashlib.sha256(x.read_bytes()).hexdigest() for x in inputs},
          'commands': []}

def save():
    (work / 'result.json').write_text(json.dumps(record, indent=2) + '\n')

save()
try:
    command = ['c++', '-std=c++20', '-Wall', '-Wextra', '-Wno-unused-parameter',
               '-I' + str(source / 'ocijail'), '-I' + str(source),
               '-I' + str(headers / 'CLI11-2.3.2/include'),
               '-I' + str(headers / 'include'), str(test), '-o', str(work / 'test')]
    for label, argv in [('compile', command), ('test', [str(work / 'test')])]:
        record['commands'].append(argv)
        save()
        with (work / (label + '.stdout')).open('w') as out, \
                (work / (label + '.stderr')).open('w') as err:
            result = subprocess.run(argv, stdout=out, stderr=err, timeout=600)
        record[label + '_exit'] = result.returncode
        save()
        if result.returncode:
            raise RuntimeError(label + ' failed; see captured output')
    lines = (work / 'test.stdout').read_text().splitlines()
    record['passed_tests'] = sum(x.startswith('PASS ') for x in lines)
    if record['passed_tests'] != 13 or lines[-1] != \
            '13 mount-planning tests passed (no mounts performed)':
        raise RuntimeError('test inventory differs from the expected 13 tests')
    record['result'] = 'PASS'
    save()
    print('PASS: 13 mount-planning tests; no guest/runtime qualification')
except Exception as error:
    record.update(result='FAIL', error=str(error))
    save()
    raise
