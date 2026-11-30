#!/usr/bin/env python3.12
"""Verify join endpoint binding, guest guards and credential handling without SSH."""
import argparse
import contextlib
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new /usr/obj work directory required')
w.mkdir(mode=0o700)
source=Path(__file__).with_name('join-worker.py')
token='abcdef.0123456789abcdef';ca='sha256:'+'a'*64
report={'result':'RUNNING','scope':'Mocked SSH protocol and failure guards only; no token issuance or guest join', 'runner_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'cases':[]}
try:
 for case in ('success','wrong-endpoint','bad-token','worker-preflight-fails','kubelet-enabled','join-fails','kubelet-start-fails','config-write-fails','cleanup-fails'):
  calls=[]
  def fake_run(command,**kwargs):
   remote=command[-1];calls.append((command,kwargs))
   if (('test -f /tests/5bsd-cloud-disposable' in remote and case=='worker-preflight-fails') or
       ('sysrc -n kubelet_enable' in remote and case=='kubelet-enabled')):
    raise subprocess.CalledProcessError(1,command)
   if 'kubeadm token create' in remote:
    endpoint='172.30.55.1:6443' if case=='wrong-endpoint' else '172.30.57.1:6443'
    credential='malformed' if case=='bad-token' else token
    return subprocess.CompletedProcess(command,0,'kubeadm join '+endpoint+' --token '+credential+' --discovery-token-ca-cert-hash '+ca+'\n','')
   if (('kubeadm join --config' in remote and case=='join-fails') or
       ('service kubelet onestart' in remote and case=='kubelet-start-fails') or
       ('cat > /root/join-config.json' in remote and case=='config-write-fails') or
       ('rm -f /root/join-config.json' in remote and case=='cleanup-fails')):
    raise subprocess.CalledProcessError(255,command)
   return subprocess.CompletedProcess(command,0,'','')
  out=w/case
  args=[str(source),'--control-plane',str(w/'cp'),'--worker',str(w/'worker'),'--worker-key',str(w/'worker-key'),'--work',str(out),'--control-plane-port','22245','--worker-port','22244','--api-endpoint','172.30.57.1:6443','--node-ip','172.30.57.3','--node-name','5bsd-matching-worker']
  stdout=io.StringIO()
  with patch.object(sys,'argv',args),patch('subprocess.run',side_effect=fake_run),contextlib.redirect_stdout(stdout):
   try:runpy.run_path(str(source),run_name='__main__')
   except SystemExit as error:code=error.code
  result=json.loads((out/'result.json').read_text())
  assert code==(0 if case=='success' else 1)
  assert token not in stdout.getvalue() and ca not in stdout.getvalue()
  assert token not in (out/'result.json').read_text()
  commands=[command[-1] for command,_ in calls]
  assert all(command.startswith('sh -c ') for command in commands)
  token_calls=[i for i,command in enumerate(commands) if 'kubeadm token create' in command]
  if case in ('worker-preflight-fails','kubelet-enabled'):assert not token_calls
  else:assert token_calls==[2]
  join_calls=[command for command in commands if 'kubeadm join --config' in command]
  writes=[(command,kw) for command,kw in calls if 'cat > /root/join-config.json' in command[-1]]
  preflight=next(command for command in commands if 'test -f /tests/5bsd-cloud-disposable' in command)
  assert 'test "$(sysrc -n kubelet_enable)" = NO' in preflight
  assert 'pgrep -x kubelet' in preflight
  if case in ('wrong-endpoint','bad-token','worker-preflight-fails','kubelet-enabled'):
   assert not writes and not join_calls
  else:
   patches=[kw for command,kw in calls if 'cat > /root/kubeadm-patches/kubeletconfiguration0+merge.json' in command[-1]]
   assert len(patches)==1
   assert json.loads(patches[0]['input'])['featureGates']['PodAndContainerStatsFromCRI'] is True
   command,kw=writes[0];cfg=json.loads(kw['input'])
   assert cfg['discovery']['bootstrapToken']['apiServerEndpoint']=='172.30.57.1:6443'
   assert cfg['nodeRegistration']['name']=='5bsd-matching-worker'
   assert cfg['nodeRegistration']['kubeletExtraArgs']==[{'name':'node-ip','value':'172.30.57.3'}]
   assert 'ignorePreflightErrors' not in cfg['nodeRegistration']
   assert command[command.index('-i')+1]==str(w/'worker-key')
   assert command[command.index('-p')+1]=='22244'
   assert sum('rm -f /root/join-config.json' in command for command in commands)==1
   assert len(join_calls)==(0 if case=='config-write-fails' else 1)
   start_calls=[i for i,command in enumerate(commands) if 'service kubelet onestart' in command]
   if case in ('join-fails','config-write-fails','worker-preflight-fails','kubelet-enabled','wrong-endpoint','bad-token'):
    assert not start_calls
   else:
    assert len(start_calls)==1 and commands.index(join_calls[0]) < start_calls[0]
   if case=='success':assert result['result']=='JOIN_AND_KUBELET_START_PASS'
   if case=='kubelet-start-fails':assert result['result']=='FAILED_INSPECT_BEFORE_RETRY'
  report['cases'].append(case)
 report['result']='PASS'
except Exception as error:report.update(result='FAIL',error=str(error))
(w/'result.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
raise SystemExit(report['result']!='PASS')
