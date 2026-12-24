#!/usr/bin/env python3.12
"""Verify fsGroup ownership and non-root ConfigMap access on the disposable worker."""
import argparse,json,re,shlex,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--probe-images',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
p.add_argument('--prefix',required=True)
p.add_argument('--observe-existing',action='store_true',help='Observe the already-created test pods without recreating them')
p.add_argument('--kinds',nargs='+',choices=['native','linux'],default=['native','linux'])
a=p.parse_args();cp=a.control_plane.resolve();w=a.worker.resolve();out=a.output.resolve()
if not all(x.is_relative_to('/usr/obj') for x in [cp,w,a.probe_images.resolve(),out]) or out.exists() or not re.fullmatch('[a-z][a-z0-9-]{0,35}',a.prefix):p.error('use lab paths, a new output, and a short pod prefix')
def run(target,args,data=None,check=True):
 d,port,user=(cp,'22240','tester') if target=='cp' else (w,'22241','root')
 r=subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',port,user+'@127.0.0.1',shlex.join(args)],input=data,text=True,capture_output=True,timeout=60)
 if check and r.returncode:raise RuntimeError(r.stderr[-2000:])
 return r
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s','-n','cloud-test']
record={'scope':'fsGroup=2000 with UID/GID 1000, disk emptyDir and mode-0440 ConfigMap; no CSI qualification','cases':[]}
def save():out.write_text(json.dumps(record,indent=2)+'\n')
try:
 run('worker',['test','-f','/tests/5bsd-cloud-disposable'])
 items=[{'apiVersion':'v1','kind':'ConfigMap','metadata':{'name':a.prefix,'namespace':'cloud-test'},'data':{'value':'group-readable-fixture'}}]
 for kind in a.kinds:
  raw=json.loads((a.probe_images/(kind+'-pod.json')).read_text())
  item=next(i for i in raw['items'] if i['kind']=='Pod') if raw['kind']=='List' else raw
  item['metadata']={'name':a.prefix+'-'+kind,'namespace':'cloud-test'}
  spec=item['spec'];spec['securityContext']={'fsGroup':2000}
  spec['volumes']=[{'name':'data','emptyDir':{}},{'name':'configuration','configMap':{'name':a.prefix,'defaultMode':288}}]
  spec['containers'][0]['volumeMounts']=[{'name':'data','mountPath':'/data'},{'name':'configuration','mountPath':'/config','readOnly':True}]
  items.append(item)
 record['manifest']={'apiVersion':'v1','kind':'List','items':items};save()
 if not a.observe_existing:run('cp',k+['create','-f','-'],json.dumps(record['manifest']))
 record['observe_existing']=a.observe_existing
 for kind in a.kinds:
  name=a.prefix+'-'+kind;deadline=time.monotonic()+180
  while True:
   pod=json.loads(run('cp',k+['get','pod',name,'-o','json']).stdout)
   if any(c['type']=='Ready' and c['status']=='True' for c in pod.get('status',{}).get('conditions',[])):break
   if time.monotonic()>deadline:raise RuntimeError(name+' readiness deadline')
   time.sleep(3)
  assert pod['spec']['securityContext']['fsGroup']==2000
  container=pod['spec']['containers'][0]
  assert container['securityContext']['runAsUser']==1000 and container['securityContext']['runAsGroup']==1000
  expected=next(i for i in items if i['metadata']['name']==name)
  assert container['image']==expected['spec']['containers'][0]['image']
  assert next(v for v in pod['spec']['volumes'] if v['name']=='configuration')['configMap']['defaultMode']==288
  uid=pod['metadata']['uid'];assert re.fullmatch('[0-9a-f-]{36}',uid)
  root='/var/db/kubelet/pods/'+uid+'/volumes/'
  groups={}
  for volume,path in [('emptyDir','kubernetes.io~empty-dir/data'),('configMap','kubernetes.io~configmap/configuration/..data/value')]:
   groups[volume]=int(run('worker',['stat','-L','-f','%g',root+path]).stdout.strip())
  read=run('cp',k+['exec',name,'--','/probe','read','/config/value'],check=False)
  case={'name':name,'podUID':uid,'groups':groups,'read_exit':read.returncode,'read_stdout':read.stdout,'read_stderr':read.stderr}
  case['result']='PASS' if all(g==2000 for g in groups.values()) and read.returncode==0 and read.stdout.strip()=='group-readable-fixture' else 'FAIL'
  record['cases'].append(case);save()
 record['result']='PASS' if all(c['result']=='PASS' for c in record['cases']) else 'FAIL'
except Exception as e:record.update(result='FAIL',error=str(e))
save();print(json.dumps({k:v for k,v in record.items() if k!='manifest'},indent=2))
raise SystemExit(record['result']!='PASS')
