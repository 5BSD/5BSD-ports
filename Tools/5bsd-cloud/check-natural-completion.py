#!/usr/bin/env python3.12
"""Create bounded native/Linux completion probes and verify automatic task cleanup."""
import argparse,json,re,shlex,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','control-plane','worker','images']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--prefix',required=True)
p.add_argument('--resume-from',type=Path,help='resume observation of the recorded pod UID after an interrupted API observation')
a=p.parse_args();work=a.work.resolve()
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [work,a.control_plane,a.worker,a.images]) or not re.fullmatch('[a-z][a-z0-9-]{0,30}',a.prefix):p.error('new /usr/obj work directory, lab paths and short prefix required')
previous={}
if a.resume_from:
 if not a.resume_from.resolve().is_relative_to('/usr/obj'):p.error('resume evidence must be under /usr/obj')
 previous={c['name']:c for c in json.loads(a.resume_from.read_text())['cases']}
work.mkdir();images=json.loads(a.images.read_text());report={'scope':'natural completion and cleanup of bounded native/Linux Kubernetes probes; no strict memory-limit qualification','cases':[]}
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.control_plane/'known_hosts'),'-i',str(a.control_plane/'id_ed25519'),'-p','22240','tester@127.0.0.1']
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s','-n','cloud-test']
def save():(work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
def api(args,data=None):
 r=subprocess.run(ssh+[shlex.join(k+args)],input=data,capture_output=True,text=True,timeout=90)
 if r.returncode:raise RuntimeError(r.stderr[-2000:])
 return r.stdout
try:
 for kind,osname in [('native','freebsd'),('linux','linux')]:
  name=a.prefix+'-'+kind
  pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':'cloud-test'},'spec':{'nodeSelector':{'kubernetes.io/os':'freebsd'},'tolerations':[{'key':'5bsd.io/os','operator':'Equal','value':'freebsd','effect':'NoSchedule'}],'restartPolicy':'Never','containers':[{'name':'probe','image':'172.30.55.1:5000/5bsd/'+kind+'-probe@'+images[osname]['manifest'],'command':['/probe','allocate','16777216','2'],'terminationMessagePath':'/tmp/termination-log','securityContext':{'runAsUser':1000,'runAsGroup':1000,'runAsNonRoot':True},'resources':{'requests':{'cpu':'10m','memory':'8Mi'},'limits':{'memory':'64Mi'}}}]}}
  case={'name':name,'manifest':pod};report['cases'].append(case);save()
  prior=previous.get(name)
  if prior:
   if prior['manifest']!=pod:raise RuntimeError('resume manifest mismatch')
   found=api(['get','pod',name,'--ignore-not-found','-o','json'])
   if found:
    created=json.loads(found)
    if prior.get('uid') and created['metadata']['uid']!=prior['uid']:raise RuntimeError('recorded pod was replaced')
   elif prior.get('uid'):raise RuntimeError('recorded pod disappeared')
   else:created=json.loads(api(['create','-f','-','-o','json'],json.dumps(pod)))
  else:created=json.loads(api(['create','-f','-','-o','json'],json.dumps(pod)))
  case['uid']=created['metadata']['uid'];save()
  deadline=time.monotonic()+240
  while True:
   actual=json.loads(api(['get','pod',name,'-o','json']));case['pod']=actual;save()
   if actual['metadata']['uid']!=case['uid']:raise RuntimeError('pod was replaced')
   if actual.get('status',{}).get('phase') in ['Succeeded','Failed']:break
   if time.monotonic()>deadline:raise RuntimeError('terminal-state deadline')
   time.sleep(3)
  term=actual['status']['containerStatuses'][0]['state']['terminated']
  if actual['status']['phase']!='Succeeded' or term['exitCode']!=0:raise RuntimeError('control workload did not succeed')
  case['logs']=api(['logs',name,'--limit-bytes=4096']);payload=json.loads(case['logs'])
  assert payload['os']==osname and payload['uid']==1000 and payload['allocated_bytes']==16777216
  cid=term['containerID'].removeprefix('cri-o://');case['container']=cid;save()
  child=work/(kind+'-cleanup')
  cmd=['python3.12',str(Path(__file__).with_name('check-stopped-cleanup.py')),'--work',str(child),'--control-plane',str(a.control_plane),'--worker',str(a.worker),'--container',cid,'--observe-only']
  r=subprocess.run(cmd,capture_output=True,text=True,timeout=300)
  (work/(kind+'-check.log')).write_text(r.stdout+r.stderr)
  if r.returncode:raise RuntimeError(kind+' automatic cleanup check failed')
  case['result']='PASS';save()
 report['result']='PASS'
except Exception as e:report.update(result='FAIL',error=str(e))
save();print(json.dumps({**{k:v for k,v in report.items() if k!='cases'},'cases':[{k:v for k,v in c.items() if k not in ['manifest','pod']} for c in report['cases']]},indent=2));raise SystemExit(report['result']!='PASS')
