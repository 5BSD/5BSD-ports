#!/usr/bin/env python3.12
"""Check stopped CRI task cleanup and retained inspection data in the disposable worker."""
import argparse,json,re,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','control-plane','worker']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--container',required=True)
p.add_argument('--observe-only',action='store_true',help='require cleanup already complete without issuing StopContainer')
a=p.parse_args(); work=a.work.resolve(); cid=a.container
if not work.is_relative_to('/usr/obj') or work.exists() or not re.fullmatch('[a-f0-9]{64}',cid):p.error('new /usr/obj evidence directory and full container ID required')
work.mkdir(); report={'container':cid,'scope':'explicit stop of an already-exited CRI container; not fresh completion or restart qualification','checks':{}}
if a.observe_only:report['scope']='observe already-completed cleanup without stopping or deleting the container'
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.control_plane/'id_ed25519'),'-p','22241','root@127.0.0.1']
cri='crictl --runtime-endpoint unix:///var/run/crio/crio.sock '
def run(name,command):
 r=subprocess.run(ssh+[command],capture_output=True,text=True,timeout=120)
 (work/(name+'.stdout')).write_text(r.stdout);(work/(name+'.stderr')).write_text(r.stderr)
 if r.returncode:raise RuntimeError(name+' exited '+str(r.returncode))
 return r.stdout
def snapshot(label):
 state=json.loads(run(label+'-inspect',cri+'inspect '+cid)); status=state['status']; report['root_path']=state['info']['runtimeSpec']['root']['path']
 logs=run(label+'-logs',cri+'logs '+cid)
 mounts=run(label+'-mounts','mount -p')
 rules=run(label+'-rules','rctl')
 jails=run(label+'-jails','jls -n name')
 run(label+'-oci-state-absent','test ! -e /var/run/ocijail/'+cid+'/state.json') if label.startswith('after') or a.observe_only else None
 return status,logs,mounts,rules,jails
try:
 run('marker','test -f /tests/5bsd-cloud-disposable')
 before=snapshot('before')
 if before[0]['state']!='CONTAINER_EXITED':raise RuntimeError('refusing to stop non-terminal container')
 for attempt in range(1 if a.observe_only else 2):
  if not a.observe_only:run('stop-'+str(attempt),cri+'stop --timeout 10 '+cid)
  after=before if a.observe_only else snapshot('after-'+str(attempt))
  if a.observe_only:
   report['checks']['terminal-status-available']=after[0].get('id')==cid and after[0].get('state')=='CONTAINER_EXITED' and isinstance(after[0].get('exitCode'),int) and bool(after[0].get('finishedAt'))
   report['checks']['logs-readable']=bool(after[1])
  else:
   for key in ['id','state','exitCode','reason','startedAt','finishedAt','logPath']:
    report['checks'][str(attempt)+'-preserved-'+key]=before[0].get(key)==after[0].get(key)
   report['checks'][str(attempt)+'-logs-retained']=bool(before[1]) and before[1]==after[1]
  report['checks'][str(attempt)+'-no-root-mounts']=report['root_path'] not in after[2]
  for label,index in [('mounts',2),('rules',3),('jails',4)]:
   report['checks'][str(attempt)+'-no-container-'+label]=cid not in after[index]
 report['result']='PASS' if all(report['checks'].values()) else 'FAIL'
except Exception as e:report.update(result='FAIL_TEST_OPERATION',error=str(e))
(work/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2));raise SystemExit(report['result']!='PASS')
