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
 for case in ('success','wrong-endpoint','bad-token','worker-preflight-fails','kubelet-enabled','join-fails','kubelet-enable-fails','kubelet-status-fails','config-write-fails','cleanup-fails','duplicate-name','duplicate-ip','invalid-node-list','generic-list','pf-success','pf-preflight-fails','pf-cni-success'):
  calls=[];proxy_calls=[]
  def fake_run(command,**kwargs):
   remote=command[-1];calls.append((command,kwargs))
   if case=='pf-preflight-fails' and 'net.pf.filter_local)" = 0' in (kwargs.get('input') or ''):
    raise subprocess.CalledProcessError(1,command)
   if (('test -f /tests/5bsd-cloud-disposable' in remote and case=='worker-preflight-fails') or
       ('sysrc -n kubelet_enable' in remote and case=='kubelet-enabled')):
    raise subprocess.CalledProcessError(1,command)
   if 'configure-matching-proxy.py' in command[1]:
    proxy_calls.append(command)
    return subprocess.CompletedProcess(command,0,json.dumps({'result':'START_REQUESTED_NOT_QUALIFIED'}),'')
   if 'node-role.kubernetes.io/control-plane' in remote and 'jsonpath' in remote:
    return subprocess.CompletedProcess(command,0,'10.244.0.0/24','')
   if 'sha256 -q /usr/local/bin/kube-proxy' in remote:
    return subprocess.CompletedProcess(command,0,'a'*64+'\n','')
   if 'jsonpath={.spec.podCIDR}' in remote and 'kubectl get node' in remote:
    return subprocess.CompletedProcess(command,0,'10.244.2.0/24','')
   if 'pfctl -sr' in remote and 'sha256 -q /etc/pf.conf' in remote:
    return subprocess.CompletedProcess(command,0,'pass all\n','')
   if 'kubectl get nodes -o json' in remote:
    nodes = []
    if case=='duplicate-name':nodes=[{'metadata':{'name':'5bsd-matching-worker'}}]
    if case=='duplicate-ip':nodes=[{'metadata':{'name':'other'},'status':{'addresses':[{'type':'InternalIP','address':'172.30.57.3'}]}}]
    inventory={'apiVersion':'v1','kind':'PodList' if case=='invalid-node-list' else ('List' if case=='generic-list' else 'NodeList'),'items':nodes}
    return subprocess.CompletedProcess(command,0,json.dumps(inventory),'')
   if 'kubeadm token create' in remote:
    endpoint='172.30.55.1:6443' if case=='wrong-endpoint' else '172.30.57.1:6443'
    credential='malformed' if case=='bad-token' else token
    return subprocess.CompletedProcess(command,0,'kubeadm join '+endpoint+' --token '+credential+' --discovery-token-ca-cert-hash '+ca+'\n','')
   if (('kubeadm join --config' in remote and case=='join-fails') or
       ('sysrc kubelet_enable=YES' in remote and case=='kubelet-enable-fails') or
       ('service kubelet status' in remote and case=='kubelet-status-fails') or
       ('cat > /root/join-config.json' in remote and case=='config-write-fails') or
       ('rm -f /root/join-config.json' in remote and case=='cleanup-fails')):
    raise subprocess.CalledProcessError(255,command)
   return subprocess.CompletedProcess(command,0,'','')
  out=w/case
  args=[str(source),'--control-plane',str(w/'cp'),'--worker',str(w/'worker'),'--worker-key',str(w/'worker-key'),'--work',str(out),'--control-plane-port','22245','--worker-port','22244','--api-endpoint','172.30.57.1:6443','--node-ip','172.30.57.3','--node-name','5bsd-matching-worker']
  if case.startswith('pf-'):
   (w/'pf.conf').write_text('pass all\n');args+=['--pf-sample',str(w/'pf.conf'),'--worker-hostname','5bsd-worker1']
   if case=='pf-cni-success':args+=['--cni-supernet','10.244.0.0/16','--loopback-registry','--cp-pod-route','--kube-proxy']
  stdout=io.StringIO()
  with patch.object(sys,'argv',args),patch('subprocess.run',side_effect=fake_run),contextlib.redirect_stdout(stdout):
   try:runpy.run_path(str(source),run_name='__main__')
   except SystemExit as error:code=error.code
  result=json.loads((out/'result.json').read_text())
  assert code==(0 if case in ('success','generic-list','pf-success','pf-cni-success') else 1)
  assert token not in stdout.getvalue() and ca not in stdout.getvalue()
  assert token not in (out/'result.json').read_text()
  commands=[command[-1] for command,_ in calls if 'configure-matching-proxy.py' not in command[1]]
  assert all(command.startswith('sh -c ') for command in commands)
  token_calls=[i for i,command in enumerate(commands) if 'kubeadm token create' in command]
  if case in ('worker-preflight-fails','kubelet-enabled','duplicate-name','duplicate-ip','invalid-node-list','pf-preflight-fails'):assert not token_calls
  else:assert token_calls==([5] if case=='pf-success' else [6] if case=='pf-cni-success' else [3])
  pf_inputs=[(kw.get('input') or '') for _,kw in calls if 'pfctl -e' in (kw.get('input') or '')]
  assert len(pf_inputs)==(1 if case in ('pf-success','pf-cni-success') else 0)
  assert result['pf_phase_applied']==(case in ('pf-success','pf-cni-success'))
  conf=[(kw.get('input') or '') for _,kw in calls if '10-matching.conflist' in (kw.get('input') or '')]
  assert len(conf)==(1 if case=='pf-cni-success' else 0)
  reg=[kw.get('input') or '' for _,kw in calls if 'registries.conf.d' in (kw.get('input') or '')]
  assert len(reg)==(1 if case=='pf-cni-success' else 0)
  assert len(proxy_calls)==(1 if case=='pf-cni-success' else 0)
  if proxy_calls:assert proxy_calls[0][proxy_calls[0].index('--proxy-sha256')+1]=='a'*64 and '--cluster-cidr' in proxy_calls[0]
  assert any('route -n add -net 10.244.0.0/24 172.30.57.1' in c for c in commands)==(case=='pf-cni-success')
  assert any('/etc/5bsd/pod-routes' in c and '10.244.2.0/24 via 172.30.57.3' in c for c in commands)==(case=='pf-cni-success')
  assert any('ip route replace' in c and '10.244.2.0/24' in c for c in commands)==(case=='pf-cni-success')
  if conf:assert '10.244.2.0/24' in conf[0] and 'hairpinMode' not in conf[0] and result['cni_conflist_written']=='10.244.2.0/24'
  if case in ('pf-success',):assert [i for i,c in enumerate(commands) if c=='sh -c \'sh -s\'']==[2,3]
  join_calls=[command for command in commands if 'kubeadm join --config' in command]
  writes=[(command,kw) for command,kw in calls if 'cat > /root/join-config.json' in command[-1]]
  preflight=next(command for command in commands if 'test -f /tests/5bsd-cloud-disposable' in command)
  assert 'test "$(sysrc -n kubelet_enable)" = NO' in preflight
  assert 'pgrep -x kubelet' in preflight
  if case in ('wrong-endpoint','bad-token','worker-preflight-fails','kubelet-enabled','duplicate-name','duplicate-ip','invalid-node-list','pf-preflight-fails'):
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
   assert len(join_calls)==(0 if case in ('config-write-fails','kubelet-enable-fails') else 1)
   enable_calls=[i for i,command in enumerate(commands) if 'sysrc kubelet_enable=YES' in command]
   status_calls=[i for i,command in enumerate(commands) if 'service kubelet status' in command]
   if case=='config-write-fails':assert not enable_calls
   else:assert len(enable_calls)==1 and commands.index(command[-1]) < enable_calls[0]
   if join_calls:assert enable_calls[0] < commands.index(join_calls[0])
   if case in ('join-fails','config-write-fails','kubelet-enable-fails'):assert not status_calls
   else:assert len(status_calls)==1 and commands.index(join_calls[0]) < status_calls[0]
   if case in ('success','generic-list','pf-success','pf-cni-success'):assert result['result']=='JOIN_AND_KUBELET_START_PASS'
   if case in ('kubelet-enable-fails','kubelet-status-fails','join-fails'):assert result['result']=='FAILED_INSPECT_BEFORE_RETRY'
  report['cases'].append(case)
 report['result']='PASS'
except Exception as error:report.update(result='FAIL',error=str(error))
(w/'result.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
raise SystemExit(report['result']!='PASS')
