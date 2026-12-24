#!/usr/bin/env python3.12
"""Check recorded suite budgets and generated commands without guest contact."""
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
    p.error('new work under /usr/obj required')
assert hashlib.sha256(a.critest_binary.read_bytes()).hexdigest() != '0' * 64
w.mkdir(mode=0o700)
runner = Path(__file__).with_name('check-cri-sandbox-lab.py')
base = [sys.executable, str(runner), '--control-plane', '/usr/obj/unused-control', '--worker', '/usr/obj/unused-worker',
        '--label', 'budget-test', '--suite', 'sandbox', '--critest-binary', str(a.critest_binary), '--critest-sha256', '0' * 64]
r = {'result': 'RUNNING', 'scope': 'Local budget/command validation; deliberately wrong binary hash prevents guest contact',
     'runner_sha256': hashlib.sha256(runner.read_bytes()).hexdigest(), 'checks': []}
try:
    scripts = {}
    for name, value in [('default', None), ('loaded', 1800), ('too-small', 59), ('too-large', 3601)]:
        target = w / name
        command = base + ['--work', str(target)]
        if value is not None:
            command += ['--suite-timeout-seconds', str(value)]
        z = subprocess.run(command, capture_output=True, text=True, timeout=60)
        (w / (name + '.stderr')).write_text(z.stderr)
        if name.startswith('too-'):
            assert z.returncode == 2 and not target.exists()
        else:
            result = json.loads((target / 'result.json').read_text())
            assert z.returncode != 0 and result['error'] == 'local test binary hash mismatch'
            seconds = value or 540
            assert result['suite_timeout_seconds'] == seconds
            assert result['process_timeout_seconds'] == seconds + 60
            assert result['ssh_observation_timeout_seconds'] == seconds + 360
            scripts[name] = (target / 'run.sh').read_text()
        r['checks'].append(name)
    assert scripts['loaded'].replace('timeout -k 10 1860 ', 'timeout -k 10 600 ').replace('--ginkgo.timeout=1800s', '--ginkgo.timeout=540s') == scripts['default']
    r['checks'].append('only-overall-suite-and-process-budget-changed')
    target = w / 'standalone-probes'
    command = base + ['--work', str(target), '--ssh-port', '22244', '--standalone-worker', '--probe-timeout-seconds', '120']
    z = subprocess.run(command, capture_output=True, text=True, timeout=60)
    result = json.loads((target / 'result.json').read_text())
    script = (target / 'run.sh').read_text()
    assert z.returncode != 0 and result['error'] == 'local test binary hash mismatch'
    assert result['cri_probe_timeout_seconds'] == 120
    assert result['ssh_observation_timeout_seconds'] == 1440
    assert result['process_timeout_seconds'] == 600 and result['suite_timeout_seconds'] == 540
    assert 'timeout -k 5 135 crictl --timeout 120s ' in script
    assert '--ginkgo.timeout=540s' in script and 'service kubelet' not in script
    r['checks'].append('standalone-probe-budget-preserves-upstream-spec-budget')
    target = w / 'container-pull-connection'
    command = base + ['--work', str(target), '--suite', 'container-basic',
                      '--test-image', 'example.invalid/fixture@sha256:' + '1' * 64,
                      '--image-storage-budget-bytes', str(1024**3),
                      '--standalone-worker', '--probe-timeout-seconds', '120']
    z = subprocess.run(command, capture_output=True, text=True, timeout=60)
    result = json.loads((target / 'result.json').read_text())
    script = (target / 'run.sh').read_text()
    assert z.returncode != 0 and result['error'] == 'local test binary hash mismatch'
    assert 'timeout -k 5 300 crictl --timeout 120s --runtime-endpoint unix:///var/run/crio/crio.sock pull ' in script
    assert '--ginkgo.timeout=540s' in script and 'timeout -k 10 600 ' in script
    assert 'service kubelet' not in script
    r['checks'].append('image-preflight-connection-budget-preserves-pull-and-spec-deadlines')
    runner_source = runner.read_text()
    assert 'stage_reserve = max(256 * 1024 * 1024, size)' in runner_source
    assert "str(stage_reserve) + '; '" in runner_source
    payload = a.critest_binary.stat().st_size
    reserve = max(256 * 1024 * 1024, payload)
    for label, available, accepted in [('below-reserve', payload + reserve - 1, False),
                                       ('at-reserve', payload + reserve, True)]:
        guard = 'test "$(( ' + str(available) + ' - ' + str(payload) + ' ))" -ge ' + str(reserve)
        z = subprocess.run(['sh', '-c', guard], capture_output=True, timeout=10)
        assert (z.returncode == 0) == accepted, (label, z.returncode, z.stderr)
        r['checks'].append('stage-space-' + label)
    for value in (4, 121):
        target = w / ('invalid-probe-' + str(value))
        z = subprocess.run(base + ['--work', str(target), '--probe-timeout-seconds', str(value)], capture_output=True, text=True, timeout=60)
        assert z.returncode == 2 and not target.exists()
    r['checks'].append('invalid-probe-budgets-rejected-before-guest-contact')
    r['result'] = 'PASS'
except Exception as error:
    r.update(result='FAIL', error=str(error))
(w / 'result.json').write_text(json.dumps(r, indent=2) + '\n')
print(json.dumps(r, indent=2))
raise SystemExit(r['result'] != 'PASS')
