#!/usr/bin/env python3.12
"""Bounded memory-limit negative test; an ignored limit is a failure, never a pass."""
import argparse,json,re,shlex,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--images',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
p.add_argument('--prefix',required=True)
p.add_argument('--hold-seconds',type=int,default=0,choices=range(31),help='optional bounded hold after allocation; requires probe supporting the hold argument')
p.add_argument('--resume-from',type=Path,help='observe existing cases after an interrupted run; never recreate an existing pod')
a=p.parse_args();cp=a.control_plane.resolve();out=a.output.resolve()
if not all(x.is_relative_to('/usr/obj') for x in [cp,a.images.resolve(),out]) or out.exists() or not re.fullmatch('[a-z][a-z0-9-]{0,30}',a.prefix):p.error('use lab paths, a new output and short prefix')
images=json.loads(a.images.read_text())
previous={}
if a.resume_from:
 if not a.resume_from.resolve().is_relative_to('/usr/obj'):p.error('resume evidence must be under /usr/obj')
 previous={c['name']:c for c in json.loads(a.resume_from.read_text())['cases']}
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p','22240','tester@127.0.0.1']
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s','-n','cloud-test']
def run(args,data=None):
 r=subprocess.run(ssh+[shlex.join(args)],input=data,text=True,capture_output=True,timeout=60)
 if r.returncode:raise RuntimeError(r.stderr[-2000:])
 return r.stdout
record={'scope':'64Mi memory limit; bounded 16Mi control and 128Mi touched allocations, sequential pods; no CPU or OOM attribution claim','hold_seconds':a.hold_seconds,'cases':[]}
def save():out.write_text(json.dumps(record,indent=2)+'\n')
try:
 for kind,osname in [('native','freebsd'),('linux','linux')]:
  for case_name,amount in [('control',16*1024*1024),('over-limit',128*1024*1024)]:
   name=a.prefix+'-'+kind+'-'+case_name
   pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':'cloud-test'},'spec':{'nodeSelector':{'kubernetes.io/os':'freebsd'},'tolerations':[{'key':'5bsd.io/os','operator':'Equal','value':'freebsd','effect':'NoSchedule'}],'restartPolicy':'Never','containers':[{'name':'probe','image':'172.30.55.1:5000/5bsd/'+kind+'-probe@'+images[osname]['manifest'],'command':['/probe','allocate',str(amount)]+([str(a.hold_seconds)] if a.hold_seconds else []),'terminationMessagePath':'/tmp/termination-log','securityContext':{'runAsUser':1000,'runAsGroup':1000,'runAsNonRoot':True},'resources':{'requests':{'cpu':'10m','memory':'8Mi'},'limits':{'memory':'64Mi'}}}]}}
   case={'name':name,'allocation_bytes':amount,'limit_bytes':64*1024*1024,'manifest':pod};record['cases'].append(case);save()
   prior=previous.get(name)
   if prior:
    if prior['manifest']!=pod:raise RuntimeError(name+' resume manifest mismatch')
    # An interrupted create can have succeeded even if its reply was lost.
    # Observe first; only a confirmed NotFound permits creation.
    found=run(k+['get','pod',name,'--ignore-not-found','-o','json'])
    if found:
     existing=json.loads(found)
     if prior.get('pod') and existing['metadata']['uid']!=prior['pod']['metadata']['uid']:raise RuntimeError(name+' pod replaced since recorded observation')
     case['resumed_uid']=existing['metadata']['uid']
    else:
     if prior.get('pod'):raise RuntimeError(name+' recorded pod disappeared')
     run(k+['create','-f','-'],json.dumps(pod))
   else:run(k+['create','-f','-'],json.dumps(pod))
   deadline=time.monotonic()+240
   while True:
    actual=json.loads(run(k+['get','pod',name,'-o','json']))
    if actual.get('status',{}).get('phase') in ['Succeeded','Failed']:break
    if time.monotonic()>deadline:raise RuntimeError(name+' terminal-state deadline')
    time.sleep(3)
   case['pod']=actual
   expected=pod['spec']['containers'][0]; observed=actual['spec']['containers'][0]
   for field in ['name','image','command','securityContext','resources']:
    if observed.get(field)!=expected[field]:raise RuntimeError(name+' unexpected container '+field)
   for field in ['nodeSelector','restartPolicy']:
    if actual['spec'].get(field)!=pod['spec'][field]:raise RuntimeError(name+' unexpected pod '+field)
   if case.get('resumed_uid') and actual['metadata']['uid']!=case['resumed_uid']:raise RuntimeError(name+' pod replaced during observation')
   case['log']=run(k+['logs',name,'--limit-bytes=4096'])
   terminated=actual['status']['containerStatuses'][0]['state'].get('terminated',{})
   if actual['status']['phase']=='Succeeded' and terminated.get('exitCode')==0:
    payload=json.loads(case['log']);assert payload['os']==osname and payload['uid']==1000 and payload['allocated_bytes']==amount and payload['heap_alloc_bytes']>=amount,payload
    case['result']='PASS' if case_name=='control' else 'FAIL_LIMIT_BYPASSED'
   else:
    case['result']='FAIL_CONTROL' if case_name=='control' else 'INCONCLUSIVE_TERMINATION'
   save()
 record['result']='FAIL' if any(c['result'].startswith('FAIL') for c in record['cases']) else 'INCONCLUSIVE'
except Exception as e:record.update(result='FAIL_TEST_OPERATION',error=str(e))
save();print(json.dumps({**{k:v for k,v in record.items() if k!='cases'},'cases':[{k:v for k,v in c.items() if k not in ['manifest','pod']} for c in record['cases']]},indent=2))
raise SystemExit(record['result']!='PASS')
