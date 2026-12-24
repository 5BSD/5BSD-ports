#!/usr/bin/env python3.12
from pathlib import Path
import contextlib,hashlib,io,json,runpy,subprocess,sys
from unittest.mock import patch
import argparse, re
parser=argparse.ArgumentParser(description='Check Linux CRI harness budget bounds and generated commands without contacting a guest.')
for name in ('work','control-plane','binary','build-report','selection','reference-script'):
 parser.add_argument('--'+name,type=Path,required=True)
parser.add_argument('--test-image',required=True)
a=parser.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):parser.error('new evidence directory under /usr/obj required')
w.mkdir(mode=0o700)
tool=Path(__file__).with_name('check-cri-linux-security-lab.py');sys.path.insert(0,str(tool.parent));selection=a.selection.read_bytes();runs=[]
base=['--control-plane',str(a.control_plane),'--binary',str(a.binary),'--build-report',str(a.build_report),'--label','parser-budget','--test-image',a.test_image]
for label,budget in [('default',None),('extended',1800),('too-small',59),('too-large',3601)]:
 out=w/label;calls=[]
 def fake(cmd,**kw):
  calls.append(cmd)
  if len(calls)==4:raise RuntimeError('TEST_STOP_BEFORE_GUEST_EXECUTION')
  assert len(calls)<=3
  return subprocess.CompletedProcess(cmd,0,stdout=selection if len(calls)==3 else b'',stderr=b'')
 argv=[str(tool),'--work',str(out),*base]+(['--suite-timeout-seconds',str(budget)] if budget is not None else [])
 with patch.object(sys,'argv',argv),patch('subprocess.run',fake),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
  try:runpy.run_path(str(tool),run_name='__main__')
  except SystemExit as e:code=e.code
  else:raise AssertionError('missing exit')
 if budget in (59,3601):assert code==2 and not calls and not out.exists()
 else:
  r=json.loads((out/'result.json').read_text());assert code==1 and r['error']=='TEST_STOP_BEFORE_GUEST_EXECUTION' and len(calls)==4
  n=540 if budget is None else budget;assert (r['suite_timeout_seconds'],r['process_timeout_seconds'],r['ssh_observation_timeout_seconds'])==(n,n+60,n+360)
 runs.append({'name':label,'result':'PASS','real_ssh_calls':0})
default_script=(w/'default/run.sh').read_text();c=(w/'extended/run.sh').read_text();assert default_script.replace('timeout -k 10 600 ','timeout -k 10 1860 ').replace('--ginkgo.timeout=540s','--ginkgo.timeout=1800s')==c
old=a.reference_script.read_text();match=re.search(r'/tmp/5bsd-cri-linux-security-([a-z0-9-]+)',old);assert match
assert default_script.replace('parser-budget',match.group(1)).replace('--ginkgo.timeout=540s','--ginkgo.timeout=9m')==old
runs.append({'name':'generated-guest-script-preserved-except-budget','result':'PASS'})
(w/'guards-result.json').write_text(json.dumps({'result':'PASS','scope':'mocked transport; no guest contacted; real archive transfer still pending','runner_sha256':hashlib.sha256(tool.read_bytes()).hexdigest(),'checks':runs},indent=2)+'\n');print('PASS: five Linux harness budget/script guards; no guest contacted')
