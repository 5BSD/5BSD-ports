#!/usr/bin/env python3.12
"""Remove recorded NNP test pods and their image cache for fresh extraction tests."""
import argparse,json,re,shlex,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for name in ['work','control-plane','worker','source','images']:p.add_argument('--'+name,type=Path,required=True)
a=p.parse_args()
if a.work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [a.work,a.control_plane,a.worker,a.source,a.images]):p.error('new evidence directory and /usr/obj lab paths required')
r=json.loads(a.source.read_text()); images=json.loads(a.images.read_text())
if len(r['cases'])!=4 or any(not re.fullmatch('nnp-[a-z0-9-]+',c['name']) or not c.get('uid') or c['manifest']['metadata']['namespace']!='cloud-test' for c in r['cases']):p.error('four recorded NNP test pods required')
refs=['172.30.55.1:5000/5bsd/'+kind+'-nnp@'+images[abi]['manifest'] for kind,abi in [('native','freebsd'),('linux','linux')]]
if any(c['manifest']['spec']['containers'][0]['image'] not in refs for c in r['cases']):p.error('image provenance mismatch')
a.work.mkdir(); report={'source':str(a.source),'images':refs,'deleted':[]};uids={c['uid'] for c in r['cases']}
base=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-i',str(a.control_plane/'id_ed25519')]
cp=base+['-o','UserKnownHostsFile='+str(a.control_plane/'known_hosts'),'-p','22240','tester@127.0.0.1'];worker=base+['-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-p','22241','root@127.0.0.1']
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s'];cri=['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock']
def save():(a.work/'result.json').write_text(json.dumps(report,indent=2)+'\n')
def run(ssh,args,label,data=None):
 x=subprocess.run(ssh+[shlex.join(args)],input=data,capture_output=True,text=True,timeout=90)
 (a.work/(label+'.stdout')).write_text(x.stdout);(a.work/(label+'.stderr')).write_text(x.stderr)
 if x.returncode:raise RuntimeError(label+': '+x.stderr[-1800:])
 return x.stdout
try:
 run(worker,['test','-f','/tests/5bsd-cloud-disposable'],'marker')
 for c in r['cases']:
  found=run(cp,k+['-n','cloud-test','get','pod',c['name'],'--ignore-not-found','-o','json'],c['name']+'-before')
  if found:
   if json.loads(found)['metadata']['uid']!=c['uid']:raise RuntimeError('refusing replacement pod')
   opts={'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':c['uid']}}
   run(cp,k+['delete','--raw=/api/v1/namespaces/cloud-test/pods/'+c['name'],'-f','-'],c['name']+'-delete',json.dumps(opts))
  report['deleted'].append(c['name']);save()
 deadline=time.monotonic()+600; attempt=0
 while True:
  label='reclaim-'+str(attempt);attempt+=1
  pods=json.loads(run(worker,cri+['pods','-o','json'],label+'-pods'))['items']
  ctrs=json.loads(run(worker,cri+['ps','-a','-o','json'],label+'-containers'))['containers']
  remaining=[s for s in pods if s['metadata']['uid'] in uids]
  remaining_ctrs=[c for c in ctrs if c.get('labels',{}).get('io.kubernetes.pod.uid') in uids]
  if not remaining and not remaining_ctrs:break
  if time.monotonic()>deadline:raise RuntimeError('runtime reclamation deadline')
  time.sleep(10)
 # Refuse removal while any unrelated CRI container uses either fixture image.
 for c in ctrs:
  if c.get('image',{}).get('image') in refs:raise RuntimeError('fixture image still used by a container')
 for i,ref in enumerate(refs):run(worker,cri+['rmi',ref],'remove-image-'+str(i))
 remaining=json.loads(run(worker,cri+['images','-o','json'],'images-after'))['images']
 digests={ref.split('@',1)[1] for ref in refs}
 if any(any(x.split('@')[-1] in digests for x in i.get('repoDigests',[])) for i in remaining):raise RuntimeError('fixture image still cached')
 for c in r['cases']:
  if run(cp,k+['-n','cloud-test','get','pod',c['name'],'--ignore-not-found','-o','json'],c['name']+'-after').strip():raise RuntimeError('API pod still present')
 report['result']='PASS'
except Exception as e:report.update(result='FAIL',error=str(e))
save();print(json.dumps(report,indent=2));raise SystemExit(report['result']!='PASS')
