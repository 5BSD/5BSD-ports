#!/usr/bin/env python3.12
"""Check ClusterIP, self-service traffic and DNS with both probe runtimes."""
import argparse,json,re,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--native-pod',default='native-probe')
p.add_argument('--linux-pod',default='linux-probe')
p.add_argument('--output',type=Path,required=True)
p.add_argument('--ssh-port',type=int,default=22240)
p.add_argument('--namespace',default='cloud-test')
p.add_argument('--cluster-domain',default='cluster.local')
a=p.parse_args();cp=a.control_plane.resolve();out=a.output.resolve()
if not cp.is_relative_to('/usr/obj') or not out.is_relative_to('/usr/obj') or out.exists():p.error('use lab paths and a new output')
label=r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
if not 1<=a.ssh_port<=65535 or not re.fullmatch(label,a.namespace):p.error('valid SSH port and namespace required')
if len(a.cluster_domain)>253 or not all(re.fullmatch(label,x) for x in a.cluster_domain.split('.')):p.error('DNS cluster domain required')
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',str(a.ssh_port),'tester@127.0.0.1']
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=20s','-n',a.namespace]
def run(args):
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=45)
 if r.returncode:raise RuntimeError(r.stderr[-2000:])
 return r.stdout
record={'scope':'IPv4 single-endpoint ClusterIP and DNS; no NodePort, policy, HA or conformance claim','cases':[],'ssh_port':a.ssh_port,'namespace':a.namespace,'cluster_domain':a.cluster_domain}
try:
 services=json.loads(run(k+['get','services','-o','json']))
 record['services']=services
 ips={s['metadata']['name']:s['spec']['clusterIP'] for s in services['items']}
 for source in [a.native_pod,a.linux_pod]:
  for service,expected in [('native-service','freebsd'),('linux-service','linux')]:
   case={'name':source+'-to-'+service}
   try:
    response=json.loads(run(k+['exec',source,'--','/probe','get','http://'+ips[service]+'/']))
    assert response['os']==expected and response['uid']==1000,response
    case.update(result='PASS',response=response)
   except Exception as e:case.update(result='FAIL',error=str(e))
   record['cases'].append(case)
  case={'name':source+'-dns'}
  try:
   answers=json.loads(run(k+['exec',source,'--','/probe','lookup','native-service.'+a.namespace+'.svc.'+a.cluster_domain]))
   assert ips['native-service'] in answers,answers
   case.update(result='PASS',answers=answers)
  except Exception as e:case.update(result='FAIL',error=str(e))
  record['cases'].append(case)
 record['result']='PASS' if all(c['result']=='PASS' for c in record['cases']) else 'FAIL'
except Exception as e:record.update(result='FAIL',error=str(e))
out.write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k!='services'},indent=2))
raise SystemExit(record['result']!='PASS')
