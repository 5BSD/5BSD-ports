#!/usr/bin/env python3.12
"""Verify actual native/Linux pod identity, non-root UID, exec and IP connectivity."""
import argparse,ipaddress,json,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--native-pod',default='native-probe')
p.add_argument('--linux-pod',default='linux-probe')
p.add_argument('--output',type=Path,required=True)
a=p.parse_args();cp=a.control_plane.resolve();output=a.output.resolve()
if not cp.is_relative_to('/usr/obj') or not output.is_relative_to('/usr/obj') or output.exists(): p.error('use lab paths and a new output file')
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p','22240','tester@127.0.0.1']
kubectl=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=20s','-n','cloud-test']
def run(args):
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=60)
 if r.returncode: raise RuntimeError(r.stderr[-3000:])
 return r.stdout
results={'scope':'two pinned static probes; not Linux distribution, service routing, limits or conformance','cases':[]}
try:
 pods=json.loads(run(kubectl+['get','pods','-o','json']))
 results['pods']=pods
 addresses={}
 for name,expected_os in [(a.native_pod,'freebsd'),(a.linux_pod,'linux')]:
  pod=next(item for item in pods['items'] if item['metadata']['name']==name)
  assert pod['spec']['nodeName']=='5bsd-worker'
  assert any(c['type']=='Ready' and c['status']=='True' for c in pod['status']['conditions'])
  addresses[name]=str(ipaddress.ip_address(pod['status']['podIP']))
  response=json.loads(run(['curl','--fail','--silent','--show-error','--max-time','15','http://'+addresses[name]+':8080/']))
  assert response['os']==expected_os and response['uid']==1000 and response['gid']==1000,response
  results['cases'].append({'name':'linux-control-plane-to-'+name,'result':'PASS','response':response})
 for source,target,expected_os in [(a.native_pod,a.linux_pod,'linux'),(a.linux_pod,a.native_pod,'freebsd')]:
  response=json.loads(run(kubectl+['exec',source,'--','/probe','get','http://'+addresses[target]+':8080/']))
  assert response['os']==expected_os and response['uid']==1000,response
  results['cases'].append({'name':source+'-exec-to-'+target,'result':'PASS','response':response})
 results['result']='PASS'
except Exception as e:
 results['result']='FAIL';results['error']=str(e)
output.write_text(json.dumps(results,indent=2)+'\n')
print(json.dumps({k:v for k,v in results.items() if k!='pods'},indent=2))
raise SystemExit(0 if results['result']=='PASS' else 1)
