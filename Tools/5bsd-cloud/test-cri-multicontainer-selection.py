#!/usr/bin/env python3.12
"""Check multi-container selection and fixture rejection without guest access."""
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
p.add_argument('--image-inventory', type=Path, help='also exercise HTTPD preflight through the full functional suite')
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new /usr/obj work directory required')
w.mkdir(mode=0o700)
tool = Path(__file__).with_name('check-cri-sandbox-lab.py')
digest = hashlib.sha256(a.critest_binary.read_bytes()).hexdigest()
stub = w/'ssh'
stub.write_text('''#!/usr/bin/env python3.12
import json,os,sys
with open(os.environ['SSH_RECORD'], 'a') as f: f.write(json.dumps(sys.argv[1:])+'\\n')
if ' images -o json' in sys.argv[-1]:
    print(json.dumps({'images': []})); sys.exit(0)
if 'inspecti registry.k8s.io/e2e-test-images/nonewprivs:1.3' in sys.argv[-1]:
    print(json.dumps({'status': {'id': 'sha256:3e3d1785c0b6ea425c9206b489e187bd62b6dff42ec9451a7ad4c88b1886b86e'}})); sys.exit(0)
if ' inspecti ' in sys.argv[-1] and 'httpd:2.4.39-4' not in sys.argv[-1]:
    print(json.dumps({'status': {'id': 'sha256:'+'1'*64}})); sys.exit(0)
if 'inspecti registry.k8s.io/e2e-test-images/httpd:2.4.39-4' not in sys.argv[-1]:
    sys.stdin.buffer.read()
    sys.exit(78)
mode=os.environ['FIXTURE_MODE']
if mode=='missing': sys.exit(1)
print(json.dumps({'status': {'id': 'sha256:'+('0'*64 if mode=='wrong' else '444b9e2765dc90f9da2738600e3d4450e37f32cdd714c7b73b1a3864fd607940')}}))
''')
stub.chmod(0o500)
r = {'result': 'RUNNING', 'scope': 'Actual binary dry-run and harness fixture guards with stub SSH; no guest runtime execution', 'checks': [], 'runner_sha256': hashlib.sha256(tool.read_bytes()).hexdigest()}
try:
    for mode, error, calls in [('missing', 'multi-container suite requires the upstream httpd fixture already cached', 1), ('wrong', 'upstream httpd fixture identity mismatch', 1), ('valid', 'candidate staging failed before service changes; inspect retained guest evidence', 2)]:
        target = w/mode
        cmd = [sys.executable, str(tool), '--work', str(target), '--control-plane', '/usr/obj/unused-cp', '--worker', '/usr/obj/unused-worker', '--label', 'multi-selection', '--suite', 'multi-container', '--standalone-worker', '--stage-test-binary', '--critest-binary', str(a.critest_binary), '--critest-sha256', digest, '--test-image', 'example.invalid/utility@sha256:'+'1'*64]
        if a.image_inventory:
            cmd[cmd.index('--suite')+1] = 'full-functional'
            cmd += ['--image-inventory', str(a.image_inventory), '--image-storage-budget-bytes', str(2*1024**3), '--web-image', 'example.invalid/web@sha256:'+'2'*64, '--hostnet-image', 'example.invalid/hostnet@sha256:'+'3'*64]
            calls += 5
        env = dict(os.environ, PATH=str(w)+':'+os.environ['PATH'], FIXTURE_MODE=mode, SSH_RECORD=str(w/(mode+'.ssh.jsonl')))
        z = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
        result = json.loads((target/'result.json').read_text())
        assert z.returncode != 0 and result['error'] == error, result
        commands = [json.loads(line) for line in (w/(mode+'.ssh.jsonl')).read_text().splitlines()]
        assert len(commands) == calls and all(command[-1] != 'sh -s' for command in commands)
        selected = [' '.join(s['ContainerHierarchyTexts']+[s['LeafNodeText']]) for suite in json.loads((target/'selection.json').read_text()) for s in suite['SpecReports'] if s.get('LeafNodeType')=='It' and s['State']!='skipped']
        expected = {'[k8s.io] Multiple Containers [Conformance] when running multiple containers in a pod should support '+name for name in ('network','container log','container exec')}
        if a.image_inventory:
            expected = set(json.loads(tool.with_name('cri-functional-cases.json').read_text()))
            assert len(selected)==67 and set(selected)==expected
        else:
            assert len(selected)==3 and set(selected)==expected
        script = (target/'run.sh').read_text()
        subprocess.run(['sh', '-n', str(target/'run.sh')], check=True)
        assert 'service kubelet' not in script
        for item in ('cni-before.txt', 'cni-after.txt', 'pf-before.txt', 'pf-after.txt', 'mounts-after.txt', 'jails-after.txt'):
            assert item in script
        r['checks'].append({'fixture': mode, 'expected_rejection': error, 'ssh_calls': calls, 'selected': sorted(selected)})
    r['result'] = 'PASS'
except Exception as e:
    r.update(result='FAIL', error=str(e))
(w/'result.json').write_text(json.dumps(r, indent=2)+'\n')
print(r['result'])
raise SystemExit(r['result'] != 'PASS')
