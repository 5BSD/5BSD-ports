#!/usr/bin/env python3.12
"""Delete successful mixed-lifecycle fixtures by UID and verify worker reclamation."""
import argparse, ipaddress, json, re, shlex, subprocess, time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for name in ['work','control-plane','worker','source']: p.add_argument('--'+name,type=Path,required=True)
p.add_argument('--resume-from',type=Path)
a=p.parse_args()
for path in [a.work,a.control_plane,a.worker,a.source]+([a.resume_from] if a.resume_from else []):
 if not path.resolve().is_relative_to('/usr/obj'): p.error('lab paths must be under /usr/obj')
if a.work.exists(): p.error('new evidence directory required')
source=json.loads(a.source.read_text())
if source.get('result')!='PASS': p.error('successful mixed-lifecycle evidence required')
prior=json.loads(a.resume_from.read_text()) if a.resume_from else None
if prior and prior['source']!=str(a.source.resolve()): p.error('resume source mismatch')
a.work.mkdir()
report={'source':str(a.source.resolve()),'scope':'normal API deletion of two mixed-ABI fixtures; CRI, jail, mount, OCI, CNI lease and interface reclamation','cases':[]}
base=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-i',str(a.control_plane/'id_ed25519')]
cp=base+['-o','UserKnownHostsFile='+str(a.control_plane/'known_hosts'),'-p','22240','tester@127.0.0.1']
worker=base+['-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-p','22241','root@127.0.0.1']
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s']
cri=['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock']
def save(): (a.work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
def run(ssh,args,label,data=None):
 r=subprocess.run(ssh+[shlex.join(args)],input=data,capture_output=True,text=True,timeout=90)
 (a.work/(label+'.stdout')).write_text(r.stdout); (a.work/(label+'.stderr')).write_text(r.stderr)
 if r.returncode: raise RuntimeError(label+': '+r.stderr[-1200:])
 return r.stdout
def api(args,label,data=None): return run(cp,k+args,label,data)
def guest(args,label): return run(worker,args,label)
def ident(s):
 if not re.fullmatch('[a-f0-9]{64}',s): raise RuntimeError('invalid runtime ID')
 return s
try:
 guest(['test','-f','/tests/5bsd-cloud-disposable'],'marker')
 for original in source['cases']:
  name=original['name']; uid=original['uid']
  if not re.fullmatch('mixed-lifecycle-[a-z0-9-]+',name) or original['manifest']['metadata']['namespace']!='cloud-test': raise RuntimeError('not a mixed lifecycle fixture')
  case=next((c.copy() for c in prior['cases'] if c['name']==name),None) if prior else None
  if case is None:
   case={'name':name,'uid':uid}; report['cases'].append(case); save()
   pod=json.loads(api(['-n','cloud-test','get','pod',name,'-o','json'],name+'-before-pod'))
   if pod['metadata']['uid']!=uid: raise RuntimeError('fixture pod replaced')
   pods=json.loads(guest(cri+['pods','-o','json'],name+'-before-sandboxes'))['items']
   matches=[s for s in pods if s['metadata']['uid']==uid]
   if len(matches)!=1 or matches[0]['state']!='SANDBOX_READY': raise RuntimeError('expected one live fixture sandbox')
   sid=ident(matches[0]['id']); case['sandbox']=sid
   statuses=pod['status']['initContainerStatuses']+pod['status']['containerStatuses']
   case['containers']=[ident(s['containerID'].removeprefix('cri-o://')) for s in statuses]
   info=json.loads(guest(cri+['inspectp',sid],name+'-before-sandbox'))
   spec=info['info']['runtimeSpec']; case['roots']=[spec['root']['path']]
   cni=json.loads(spec['annotations']['io.kubernetes.cri-o.CNIResult'])
   case['interfaces']=[i['name'] for i in cni['interfaces'] if i['name'].startswith('vnet') and not i.get('sandbox')]
   if len(case['interfaces'])!=1: raise RuntimeError('expected one pod vnet peer')
   ip=str(ipaddress.ip_address(pod['status']['podIP'])); case['lease']='/var/run/cni/networks/cloud-test/'+ip
   lease=guest(['cat',case['lease']],name+'-before-lease')
   if lease.splitlines()[0]!=sid: raise RuntimeError('CNI lease does not belong to sandbox')
   for cid in case['containers']:
    info=json.loads(guest(cri+['inspect',cid],name+'-before-'+cid))
    case['roots'].append(info['info']['runtimeSpec']['root']['path'])
   case['prepared']=True; save()
  else:
   if case['uid']!=uid or not case.get('prepared'): raise RuntimeError('incomplete or mismatched resume baseline')
   report['cases'].append(case); save()
  if not case.get('delete_accepted'):
   # API UID precondition prevents deletion of any replacement with the same name.
   options={'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':uid}}
   api(['delete','--raw=/api/v1/namespaces/cloud-test/pods/'+name,'-f','-'],name+'-delete',json.dumps(options))
   case['delete_accepted']=True; save()
  deadline=time.monotonic()+600; attempt=0
  while True:
   label=name+'-after-'+str(attempt); attempt+=1
   pods=json.loads(guest(cri+['pods','-o','json'],label+'-sandboxes'))['items']
   ctrs=json.loads(guest(cri+['ps','-a','-o','json'],label+'-containers'))['containers']
   mounts=guest(['mount','-p'],label+'-mounts'); jails=guest(['jls','-n','name'],label+'-jails'); rules=guest(['rctl'],label+'-rules')
   interfaces=guest(['ifconfig','-l'],label+'-interfaces').split()
   ids=[case['sandbox']]+case['containers']
   paths=[case['lease']]+['/var/run/ocijail/'+cid+'/state.json' for cid in ids]
   # Print only paths still present. Every path is derived from validated IDs/IP.
   script='for path do if test -e "$path"; then printf "%s\\n" "$path"; fi; done'
   remaining=guest(['sh','-c',script,'sh']+paths,label+'-remaining-paths')
   api_pod=api(['-n','cloud-test','get','pod',name,'--ignore-not-found','-o','json'],label+'-pod')
   checks={'api-pod-absent':not api_pod.strip(),'sandbox-record-absent':not any(s['metadata']['uid']==uid for s in pods),'container-records-absent':not any(c['id'] in ids or c.get('podSandboxId')==case['sandbox'] for c in ctrs),'no-mounts':not any(x in mounts for x in ids+[uid]+case['roots']),'no-jails':not any(x in jails for x in ids),'no-rules':not any(x in rules for x in ids),'no-vnet-peer':not any(x in interfaces for x in case['interfaces']),'no-lease-or-oci-state':not remaining.strip()}
   case['checks']=checks; case['last_snapshot']=label; save()
   if all(checks.values()): case['result']='PASS'; save(); break
   if time.monotonic()>deadline: raise RuntimeError(name+' reclamation deadline')
   time.sleep(10)
 report['result']='PASS'
except Exception as e: report.update(result='FAIL',error=str(e))
save(); print(json.dumps({**{k:v for k,v in report.items() if k!='cases'},'cases':[{k:v for k,v in c.items() if k in ['name','uid','checks','result']} for c in report['cases']]},indent=2)); raise SystemExit(report['result']!='PASS')
