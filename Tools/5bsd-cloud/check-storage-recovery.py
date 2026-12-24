#!/usr/bin/env python3.12
"""Exercise emptyDir, read-only ConfigMap mounts and CRI-stop recovery in the lab."""
import argparse,json,shlex,subprocess,time
from pathlib import Path

# Fixed-name fixtures previously overwrote existing cluster objects.
# Keep this disabled until an ownership-safe lifecycle is integrated.
if __name__ == "__main__":
 print("storage recovery helper disabled: fixture ownership is not yet safe", file=__import__("sys").stderr)
 raise SystemExit(2)
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--probe-images',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
p.add_argument('--resume-from',type=Path,help='Preserved failed run; observe completed restart before attempting another stop')
a=p.parse_args();cp=a.control_plane.resolve();w=a.worker.resolve();out=a.output.resolve()
if not all(x.is_relative_to('/usr/obj') for x in [cp,w,a.probe_images.resolve(),out]) or out.exists():p.error('use lab paths and a new output')
previous={}
if a.resume_from:
 if not a.resume_from.resolve().is_relative_to('/usr/obj'):p.error('resume evidence must be a lab path')
 previous=json.loads(a.resume_from.read_text())
record={'scope':'disk emptyDir and ConfigMap on one worker; no persistent-volume, quota or node-reboot acceptance','cases':[]}
def save():out.write_text(json.dumps(record,indent=2)+'\n')
def run(target,args,data=None,check=True):
 d,port,user=(cp,'22240','tester') if target=='cp' else (w,'22241','root')
 r=subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',port,user+'@127.0.0.1',shlex.join(args)],input=data,text=True,capture_output=True,timeout=60)
 if check and r.returncode:raise RuntimeError(r.stderr[-2500:])
 return r
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s','-n','cloud-test']
def pod(name):return json.loads(run('cp',k+['get','pod',name,'-o','json']).stdout)
def ready(name,old=None):
 end=time.monotonic()+180
 while True:
  item=pod(name);status=item.get('status',{});containers=status.get('containerStatuses',[])
  if containers and any(c['type']=='Ready' and c['status']=='True' for c in status.get('conditions',[])):
   cs=containers[0]
   if old is None or (cs.get('containerID')!=old and cs.get('restartCount',0)>0):return item
  if time.monotonic()>end:raise RuntimeError(name+' readiness/restart deadline')
  time.sleep(3)
def success(name,**data):record['cases'].append({'name':name,'result':'PASS',**data});save()
try:
 run('worker',['test','-f','/tests/5bsd-cloud-disposable'])
 items=[{'apiVersion':'v1','kind':'ConfigMap','metadata':{'name':'storage-probe','namespace':'cloud-test'},'data':{'value':'config-fixture'}}]
 for kind in ['native','linux']:
  raw=json.loads((a.probe_images/(kind+'-pod.json')).read_text())
  item=next(x for x in raw['items'] if x['kind']=='Pod') if raw['kind']=='List' else raw
  item['metadata']={'name':kind+'-storage','namespace':'cloud-test','labels':{'app':kind+'-storage'}}
  spec=item['spec'];spec['restartPolicy']='Always'
  spec['volumes']=[{'name':'data','emptyDir':{}},{'name':'configuration','configMap':{'name':'storage-probe','defaultMode':438}}]
  # Mode 0666 makes a failed write meaningful: the mount must enforce read-only.
  spec['containers'][0]['volumeMounts']=[{'name':'data','mountPath':'/data'},{'name':'configuration','mountPath':'/config','readOnly':True}]
  items.append(item)
 manifest={'apiVersion':'v1','kind':'List','items':items};record['manifest']=manifest;save()
 run('cp',k+['apply','-f','-'],json.dumps(manifest))
 for kind in ['native','linux']:
  name=kind+'-storage';initial=ready(name);cs=initial['status']['containerStatuses'][0];old=cs['containerID']
  prior=next((c for c in previous.get('cases',[]) if c['name']==name+'-ready'),None)
  recovered_already=False
  if prior and prior['containerID']!=old:
   assert cs.get('lastState',{}).get('terminated',{}).get('containerID')==prior['containerID'],'unrelated restart; inspect before continuing'
   old=prior['containerID'];recovered_already=True
  success(name+'-ready',containerID=old)
  assert run('cp',k+['exec',name,'--','/probe','read','/config/value']).stdout.strip()=='config-fixture'
  denial=run('cp',k+['exec',name,'--','/probe','write','/config/value','must-not-change'],check=False)
  assert denial.returncode and 'read-only file system' in denial.stderr.lower(),denial.stderr
  assert run('cp',k+['exec',name,'--','/probe','read','/config/value']).stdout.strip()=='config-fixture'
  success(name+'-readonly-config',stderr=denial.stderr)
  value='retained-'+kind
  if not recovered_already:run('cp',k+['exec',name,'--','/probe','write','/data/value',value])
  assert run('cp',k+['exec',name,'--','/probe','read','/data/value']).stdout.strip()==value
  success(name+'-nonroot-emptydir')
  cid=old.removeprefix('cri-o://');assert len(cid)==64 and all(c in '0123456789abcdef' for c in cid)
  if not recovered_already:run('worker',['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','stop','--timeout','10',cid])
  recovered=ready(name,old);new=recovered['status']['containerStatuses'][0]
  assert recovered['metadata']['uid']==initial['metadata']['uid']
  assert run('cp',k+['exec',name,'--','/probe','read','/data/value']).stdout.strip()==value
  success(name+'-restart-retains-emptydir',containerID=new['containerID'],restartCount=new['restartCount'],podUID=recovered['metadata']['uid'])
 record['result']='PASS'
 if a.resume_from:record['resume_source']=str(a.resume_from.resolve())
except Exception as e:record.update(result='FAIL',error=str(e))
save();print(json.dumps({k:v for k,v in record.items() if k!='manifest'},indent=2))
raise SystemExit(record['result']!='PASS')
