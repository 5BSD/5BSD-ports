#!/usr/bin/env python3.12
"""Verify image-suite storage guards without contacting a guest."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--critest-binary', type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new work directory under /usr/obj required')
runner = Path(__file__).with_name('check-cri-sandbox-lab.py')
# A deliberately incorrect binary hash guarantees that even the accepted
# budget configuration stops at the local binary guard, before SSH.
assert hashlib.sha256(a.critest_binary.read_bytes()).hexdigest() != '0' * 64
w.mkdir(mode=0o700)
r = {'result': 'RUNNING', 'scope': 'Local CLI rejection and generated shell reserve boundaries; no guest contacted',
     'runner_sha256': hashlib.sha256(runner.read_bytes()).hexdigest(), 'checks': []}
try:
    base = [sys.executable, str(runner), '--control-plane', '/usr/obj/unused-control', '--worker', '/usr/obj/unused-worker',
            '--label', 'budget-test', '--suite', 'image-management', '--image-inventory', '/usr/obj/unused-inventory',
            '--critest-binary', str(a.critest_binary), '--critest-sha256', '0' * 64]
    for label, budget in [('missing', None), ('zero', 0), ('negative', -1), ('oversize', 32 * 1024**3 + 1)]:
        dest = w / label
        cmd = base + ['--work', str(dest)]
        if budget is not None:
            cmd += ['--image-storage-budget-bytes', str(budget)]
        z = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        (w / (label + '.stderr')).write_text(z.stderr)
        assert z.returncode == 2 and not dest.exists(), label
        r['checks'].append(label)
    budget = 1024**3
    dest = w / 'generated'
    z = subprocess.run(base + ['--work', str(dest), '--image-storage-budget-bytes', str(budget)], capture_output=True, text=True, timeout=60)
    result = json.loads((dest / 'result.json').read_text())
    assert z.returncode != 0 and result['error'] == 'local test binary hash mismatch'
    script = (dest / 'run.sh').read_text()
    start = script.index('df -Pk /var/db/containers/storage')
    end = script.index('\ntimeout -k 5 45 crictl', start)
    assert start < script.index('service kubelet stop')
    guard = script[start:end].replace('/tmp/5bsd-critest-budget-test/image-disk-before.txt', str(w / 'df.txt'))
    total = 12 * 1024**2
    reserve = (total * 1024 + 4) // 5
    minimum = (budget + reserve + 1023) // 1024
    for label, free, code in [('below-reserve', minimum - 1, 66), ('at-reserve', minimum, 0)]:
        mock = "df() { printf '%s\\n' 'Filesystem 1K-blocks Used Avail Capacity Mounted' '/dev/test " + str(total) + ' 0 ' + str(free) + " 0% /'; }\n"
        z = subprocess.run(['sh', '-c', 'set -eu\n' + mock + guard + '\necho ACCEPTED'], capture_output=True, text=True, timeout=10)
        assert z.returncode == code, (label, z.returncode, z.stderr)
        assert ('ACCEPTED' in z.stdout) == (code == 0)
        r['checks'].append(label)
    r['result'] = 'PASS'
except Exception as error:
    r.update(result='FAIL', error=str(error))
(w / 'result.json').write_text(json.dumps(r, indent=2) + '\n')
print(json.dumps(r, indent=2))
raise SystemExit(r['result'] != 'PASS')
