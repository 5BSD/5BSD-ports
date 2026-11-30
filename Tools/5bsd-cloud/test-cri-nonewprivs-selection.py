#!/usr/bin/env python3.12
"""Reject missing/changed fixed fixtures before any CRI test guest mutation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--critest-binary', type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new /usr/obj work directory required')
w.mkdir(mode=0o700)
tool = Path(__file__).with_name('check-cri-sandbox-lab.py')
digest = hashlib.sha256(a.critest_binary.read_bytes()).hexdigest()
expected = {'[k8s.io] Security Context NoNewPrivs should ' + text for text in
            ('not allow privilege escalation when true', 'allow privilege escalation when false')}
stub = w/'ssh'
stub.write_text('''#!/usr/bin/env python3.12
import json,os,sys
with open(os.environ['SSH_RECORD'], 'a') as f: f.write(json.dumps(sys.argv[1:])+'\\n')
if 'inspecti registry.k8s.io/e2e-test-images/nonewprivs:1.3' not in sys.argv[-1]:
    sys.stdin.buffer.read()
    sys.exit(78)
mode=os.environ['FIXTURE_MODE']
if mode=='missing': sys.exit(1)
print(json.dumps({'status': {'id': 'sha256:'+('0'*64 if mode=='wrong' else '3e3d1785c0b6ea425c9206b489e187bd62b6dff42ec9451a7ad4c88b1886b86e')}}))
''')
stub.chmod(0o500)
r = {'result': 'RUNNING', 'scope': 'Real binary selection and stub SSH guard checks; no guest execution', 'checks': []}
try:
    for mode, error, calls in [
        ('missing', 'NoNewPrivs suite requires the upstream fixture already cached', 1),
        ('wrong', 'upstream NoNewPrivs fixture identity mismatch', 1),
        ('valid', 'candidate staging failed before service changes; inspect retained guest evidence', 2),
    ]:
        target = w/mode
        cmd = [sys.executable, str(tool), '--work', str(target), '--control-plane', '/usr/obj/unused-cp', '--worker', '/usr/obj/unused-worker', '--label', 'nnp-selection', '--suite', 'security-nonewprivs', '--standalone-worker', '--stage-test-binary', '--critest-binary', str(a.critest_binary), '--critest-sha256', digest]
        env = dict(os.environ, PATH=str(w)+':'+os.environ['PATH'], FIXTURE_MODE=mode, SSH_RECORD=str(w/(mode+'.ssh.jsonl')))
        z = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
        result = json.loads((target/'result.json').read_text())
        assert z.returncode != 0 and result['error'] == error, result
        commands = [json.loads(line) for line in (w/(mode+'.ssh.jsonl')).read_text().splitlines()]
        assert len(commands) == calls and all(command[-1] != 'sh -s' for command in commands)
        selected = [' '.join(s['ContainerHierarchyTexts']+[s['LeafNodeText']]) for suite in json.loads((target/'selection.json').read_text()) for s in suite['SpecReports'] if s.get('LeafNodeType')=='It' and s['State']!='skipped']
        assert len(selected)==2 and set(selected)==expected
        script = (target/'run.sh').read_text()
        subprocess.run(['sh', '-n', str(target/'run.sh')], check=True)
        assert 'service kubelet' not in script
        r['checks'].append({'fixture': mode, 'expected_rejection': error, 'ssh_calls': calls, 'selected': sorted(selected)})
    r['result'] = 'PASS'
except Exception as e:
    r.update(result='FAIL', error=str(e))
(w/'result.json').write_text(json.dumps(r, indent=2)+'\n')
print(r['result'])
raise SystemExit(r['result'] != 'PASS')
