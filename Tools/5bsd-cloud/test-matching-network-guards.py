#!/usr/bin/env python3.12
"""Exercise actual generated inventory guards without guest or PF access."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new evidence directory under /usr/obj required')
source = Path(__file__).with_name('configure-matching-network.py')
data = source.read_bytes()
tree = ast.parse(data)
script = next(ast.literal_eval(n.value) for n in tree.body
              if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'script' for t in n.targets))
lines = script.splitlines()
w.mkdir(mode=0o700)
report = {'result': 'RUNNING', 'source_sha256': hashlib.sha256(data).hexdigest(),
          'scope': 'Actual shell inventory guards with stub commands; no network mutation or guest access', 'cases': []}
try:
    for variable, executable, valid in [('pods', 'crictl', ''), ('rules', 'pfctl', ''), ('local_filter', 'sysctl', '0')]:
        start = next(i for i, line in enumerate(lines) if line.startswith(variable + '=$('))
        guard = '\n'.join(lines[start:start + 2])
        for label, status, output, accepted in [('valid', 0, valid, True), ('unexpected-value', 0, 'existing', False),
                                                ('query-error', 1, '', False), ('query-error-with-valid-output', 2, valid, False),
                                                ('missing-command', 127, '', False)]:
            body = 'set -eu\n' + executable + '() { printf %s ' + repr(output) + '; return ' + str(status) + '; }\n'
            body += guard + '\nprintf GUARD_ACCEPTED\n'
            result = subprocess.run(['sh', '-c', body], capture_output=True, text=True, timeout=10)
            actual = result.returncode == 0 and result.stdout.endswith('GUARD_ACCEPTED')
            assert actual == accepted, (variable, label, result.returncode, result.stdout, result.stderr)
            report['cases'].append({'inventory': variable, 'case': label, 'accepted': actual, 'exit_code': result.returncode})
    report['result'] = 'PASS'
except Exception as error:
    report.update(result='FAIL', error=str(error))
(w / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
raise SystemExit(report['result'] != 'PASS')
