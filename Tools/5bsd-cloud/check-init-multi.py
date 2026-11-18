#!/usr/bin/env python3.12
"""Qualify init ordering and completed-sibling cleanup in mixed-ABI pods."""
import argparse,json,re,shlex,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','control-plane','worker','images']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--prefix',required=True)
p.add_argument('--resume-from',type=Path)
a=p.parse_args();work=a.work.resolve()
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [work,a.control_plane,a.worker,a.images]) or not re.fullmatch('[a-z][a-z0-9-]{0,30}',a.prefix):p.error('new /usr/obj work path, lab paths and short prefix required')
previous={}
if a.resume_from:
 if not a.resume_from.resolve().is_relative_to('/usr/obj'):p.error('resume evidence must be under /usr/obj')
 previous={c['name']:c for c in json.loads(a.resume_from.read_text())['cases']}
work.mkdir();images=json.loads(a.images.read_text());report={'scope':'mixed-ABI init and application containers, shared emptyDir, automatic cleanup with a surviving sibling; no sidecar restart semantics or pod-deletion qualification','cases':[]}
sshbase=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-i',str(a.control_plane/'id_ed25519')]
cp=sshbase+['-o','UserKnownHostsFile='+str(a.control_plane/'known_hosts'),'-p','22240','tester@127.0.0.1']
worker=sshbase+['-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-p','22241','root@127.0.0.1']
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s','-n','cloud-test']
def save():(work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
def run(ssh,cmd,data=None):
 r=subprocess.run(ssh+[shlex.join(cmd)],input=data,capture_output=True,text=True,timeout=90)
 if r.returncode:raise RuntimeError(r.stderr[-2000:])
 return r.stdout
def api(args,data=None):return run(cp,k+args,data)
def container(name,kind,args):
 osname='freebsd' if kind=='native' else 'linux'
 return {'name':name,'image':'172.30.55.1:5000/5bsd/'+kind+'-probe@'+images[osname]['manifest'],'command':['/probe']+args,'terminationMessagePath':'/tmp/termination-log','securityContext':{'runAsUser':1000,'runAsGroup':1000,'runAsNonRoot':True},'volumeMounts':[{'name':'shared','mountPath':'/data'}],'resources':{'requests':{'cpu':'10m','memory':'8Mi'},'limits':{'memory':'64Mi'}}}
try:
 run(worker,['test','-f','/tests/5bsd-cloud-disposable'])
 for kind,other in [('native','linux'),('linux','native')]:
  name=a.prefix+'-'+kind;value='initialized-by-'+other
  pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':'cloud-test'},'spec':{'nodeSelector':{'kubernetes.io/os':'freebsd'},'tolerations':[{'key':'5bsd.io/os','operator':'Equal','value':'freebsd','effect':'NoSchedule'}],'restartPolicy':'Never','securityContext':{'fsGroup':2000},'volumes':[{'name':'shared','emptyDir':{}}],'initContainers':[container('initialize',other,['write','/data/value',value])],'containers':[container('server',kind,['serve']),container('reader',other,['read','/data/value'])]}}
  case={'name':name,'manifest':pod};report['cases'].append(case);save()
  prior=previous.get(name)
  if prior:
   if prior['manifest']!=pod:raise RuntimeError('resume manifest mismatch')
   found=api(['get','pod',name,'--ignore-not-found','-o','json'])
   if found:
    created=json.loads(found)
    if prior.get('uid') and created['metadata']['uid']!=prior['uid']:raise RuntimeError('recorded pod replaced')
   elif prior.get('uid'):raise RuntimeError('recorded pod disappeared')
   else:created=json.loads(api(['create','-f','-','-o','json'],json.dumps(pod)))
  else:created=json.loads(api(['create','-f','-','-o','json'],json.dumps(pod)))
  case['uid']=created['metadata']['uid'];save();deadline=time.monotonic()+360
  while True:
   actual=json.loads(api(['get','pod',name,'-o','json']));case['pod']=actual;save()
   if actual['metadata']['uid']!=case['uid']:raise RuntimeError('pod replaced during observation')
   status=actual.get('status',{});init=status.get('initContainerStatuses',[])
   apps={c['name']:c for c in status.get('containerStatuses',[])}
   if init and 'terminated' in init[0].get('state',{}) and 'server' in apps and 'running' in apps['server'].get('state',{}) and 'reader' in apps and 'terminated' in apps['reader'].get('state',{}):break
   if status.get('phase')=='Failed':raise RuntimeError('pod failed')
   if time.monotonic()>deadline:raise RuntimeError('init/application state deadline')
   time.sleep(3)
  assert init[0]['state']['terminated']['exitCode']==0 and apps['reader']['state']['terminated']['exitCode']==0
  assert apps['server']['restartCount']==0
  case['reader_log']=api(['logs',name,'-c','reader','--limit-bytes=4096']);assert case['reader_log'].strip()==value
  case['init_log']=api(['logs',name,'-c','initialize','--limit-bytes=4096']);assert case['init_log'].strip()=='write complete'
  for role,cs in [('initialize',init[0]),('reader',apps['reader'])]:
   cid=cs['containerID'].removeprefix('cri-o://');assert re.fullmatch('[a-f0-9]{64}',cid)
   child=work/(kind+'-'+role+'-cleanup')
   cmd=['python3.12',str(Path(__file__).with_name('check-stopped-cleanup.py')),'--work',str(child),'--control-plane',str(a.control_plane),'--worker',str(a.worker),'--container',cid,'--observe-only']
   r=subprocess.run(cmd,capture_output=True,text=True,timeout=300)
   (work/(kind+'-'+role+'-cleanup.log')).write_text(r.stdout+r.stderr)
   if r.returncode:raise RuntimeError(role+' automatic cleanup failed')
  # The surviving sibling must still execute, serve and read the init volume.
  case['server_response']=json.loads(api(['exec',name,'-c','server','--','/probe','get','http://127.0.0.1:8080/']))
  assert case['server_response']['os']==('freebsd' if kind=='native' else 'linux') and case['server_response']['uid']==1000
  case['server_read']=api(['exec',name,'-c','server','--','/probe','read','/data/value']);assert case['server_read'].strip()==value
  final=json.loads(api(['get','pod',name,'-o','json']));case['pod_after']=final
  server=next(c for c in final['status']['containerStatuses'] if c['name']=='server')
  assert final['metadata']['uid']==case['uid'] and server['containerID']==apps['server']['containerID'] and 'running' in server['state']
  case['result']='PASS';save()
 report['result']='PASS'
except Exception as e:report.update(result='FAIL',error=str(e))
save();print(json.dumps({**{k:v for k,v in report.items() if k!='cases'},'cases':[{k:v for k,v in c.items() if k not in ['manifest','pod','pod_after']} for c in report['cases']]},indent=2));raise SystemExit(report['result']!='PASS')
