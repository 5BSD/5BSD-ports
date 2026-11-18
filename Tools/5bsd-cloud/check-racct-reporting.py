#!/usr/bin/env python3.12
"""Compare live CRI pod memory with jail RACCT for existing native/Linux storage probes."""
import argparse,json,re,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','control-plane','worker']:p.add_argument('--'+n,type=Path,required=True)
a=p.parse_args();work=a.work.resolve()
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in [work,a.control_plane,a.worker]):p.error('new /usr/obj evidence path and lab paths required')
work.mkdir();record={'scope':'current pod resident-memory reporting versus RACCT; no peak, strict limit, CPU precision or full working-set qualification','cases':[]}
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.control_plane/'id_ed25519'),'-p','22241','root@127.0.0.1']
def run(name,cmd):
 r=subprocess.run(ssh+[shlex.join(cmd)],capture_output=True,text=True,timeout=120)
 (work/(name+'.stdout')).write_text(r.stdout);(work/(name+'.stderr')).write_text(r.stderr)
 if r.returncode:raise RuntimeError(name+' failed: '+r.stderr[-1000:])
 return r.stdout
try:
 run('marker',['test','-f','/tests/5bsd-cloud-disposable'])
 pods=json.loads(run('cri-pods',['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','statsp','-o','json']))['stats']
 for name in ['native-storage','linux-storage']:
  matches=[s for s in pods if s['attributes']['metadata']['name']==name and s['attributes']['metadata']['namespace']=='cloud-test']
  if len(matches)!=1:raise RuntimeError('expected one sandbox for '+name)
  s=matches[0];sid=s['attributes']['id'];assert re.fullmatch('[a-f0-9]{64}',sid)
  raw=run(name+'-racct',['rctl','-u','jail:'+sid]);entries={}
  for entry in raw.strip().splitlines():
   key,val=entry.split('=',1);entries[key]=int(val)
  m=s['linux']['memory'];rss=int(m['rssBytes']['value']);usage=int(m['usageBytes']['value']);working=int(m['workingSetBytes']['value']);kernel=entries['memoryuse'];virtual=entries['vmemoryuse']
  checks={'positive-resident':rss>0 and kernel>0,'usage-is-resident':usage==rss,'working-set-is-documented-rss-estimate':working==rss,'independent-kernel-sample-agrees':abs(rss-kernel)<=max(1048576,kernel//4),'control-has-large-virtual-reservation':virtual>kernel*4,'not-reporting-virtual-reservation':usage<virtual//4}
  record['cases'].append({'name':name,'sandbox':sid,'rss':rss,'usage':usage,'kernel_rss':kernel,'kernel_virtual':virtual,'checks':checks})
 record['result']='PASS' if all(all(c['checks'].values()) for c in record['cases']) else 'FAIL'
except Exception as e:record.update(result='FAIL_TEST_OPERATION',error=str(e))
(work/'result.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record,indent=2));raise SystemExit(record['result']!='PASS')
