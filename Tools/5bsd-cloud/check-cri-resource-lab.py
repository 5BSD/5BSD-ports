#!/usr/bin/env python3.12
"""Run a pinned resource batch in the marked, idle two-CPU standalone guest."""
from pathlib import Path
import argparse,hashlib,json,shlex,subprocess,tarfile
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--work',type=Path,required=True)
parser.add_argument('--runtime-build-report',type=Path,required=True)
parser.add_argument('--crio-build-report',type=Path,required=True)
parser.add_argument('--worker',type=Path,required=True)
parser.add_argument('--ssh-key',type=Path,required=True)
parser.add_argument('--ssh-port',type=int,default=22250)
parser.add_argument('--abi',choices=('both','freebsd','linux'),default='both')
parser.add_argument('--history-only',action='store_true')
parser.add_argument('--concurrent-only',action='store_true')
parser.add_argument('--check-stopped-history',action='store_true')
a=parser.parse_args()
for path in (a.work,a.runtime_build_report,a.crio_build_report,a.worker,a.ssh_key):
 if not path.resolve().is_relative_to('/usr/obj'):
  parser.error('all lab paths must be under /usr/obj')
if not 1<=a.ssh_port<=65535:parser.error('invalid SSH port')
d=a.work.resolve();label=d.name;abi=a.abi
if not label or len(label)>80 or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-' for c in label):
 parser.error('work basename must contain 1..80 lowercase letters, digits or hyphens')
if d.exists():parser.error('use a fresh work directory')
t=Path(__file__).resolve().parent
opr=json.loads(a.runtime_build_report.read_text())
cpr=json.loads(a.crio_build_report.read_text())
assert opr['result']==cpr['result']=='PASS'
assert cpr['resource_validation']=='PASS'
assert cpr['resource_identity_validation']=='PASS'
runtime=Path(opr['binary']).resolve()
assert runtime.is_relative_to('/usr/obj')
assert hashlib.sha256(runtime.read_bytes()).hexdigest()==opr['binary_sha256']
d.mkdir(mode=0o700);guest='/tmp/'+label
script=(t/'guest-cri-cpu-update.py').read_bytes();(d/'guest.py').write_bytes(script)
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker.resolve()/'known_hosts'),'-i',str(a.ssh_key.resolve()),'-p',str(a.ssh_port),'root@127.0.0.1']
r={'result':'RUNNING','guest_script_sha256':hashlib.sha256(script).hexdigest(),'runtime_sha256':opr['binary_sha256'],'crio_sha256':cpr['stage_binary_sha256'],'abi_selection':abi,'test_selection':'concurrent-only' if a.concurrent_only else ('history-only' if a.history_only else 'full-resource-batch'),'scope':'Standalone CRI resources; not Kubernetes resize qualification','runtime_build_report':str(a.runtime_build_report.resolve()),'crio_build_report':str(a.crio_build_report.resolve())}
def save():(d/'result.json').write_text(json.dumps(r,indent=2)+'\n')
r['host_load_before']=subprocess.check_output(['uptime'],text=True).strip()
r['host_swap_before']=subprocess.check_output(['swapinfo','-h'],text=True)
save()
try:
 with tarfile.open(d/'payload.tar','w') as archive:
  archive.add(d/'guest.py',arcname='guest.py');archive.add(runtime,arcname='ocijail')
 stage='set -eu\n[ -f /tests/5bsd-cloud-disposable ]\n[ "$(hostname)" = 5bsd-crio-softupdates ]\nmkdir -m 700 '+guest+'\ntar -xf - -C '+guest+'\nchmod 555 '+guest+'/ocijail\n'
 with (d/'payload.tar').open('rb') as stream:
  subprocess.run(ssh+['sh -c '+shlex.quote(stage)],stdin=stream,check=True,timeout=180)
 command=['python3.12',guest+'/guest.py','--runtime',guest+'/ocijail','--runtime-sha256',opr['binary_sha256'],'--crio-sha256',cpr['stage_binary_sha256'],'--abi',abi]
 if a.history_only:command.append('--history-only')
 if a.concurrent_only:command.append('--concurrent-only')
 if a.check_stopped_history:command.append('--check-stopped-history')
 with (d/'stdout').open('wb') as out,(d/'stderr').open('wb') as err:
  p=subprocess.run(ssh+[shlex.join(command)],stdout=out,stderr=err,timeout=1800)
 r['ssh_exit']=p.returncode
 result=subprocess.check_output(ssh+['cat '+guest+'/result.json'],timeout=180)
 (d/'guest-result.json').write_bytes(result);r['result']=json.loads(result)['result']
 if r['result']=='RUNNING':r['result']='INCOMPLETE_INSPECT_GUEST_BEFORE_RETRY'
 elif p.returncode!=0:r['result']='FAIL_SSH_EXIT' if r['result']=='PASS' else 'FAIL'
 with (d/'guest-evidence.tar.gz').open('wb') as out:
  subprocess.run(ssh+['tar -czf - -C '+guest+' .'],stdout=out,check=True,timeout=180)
 r['evidence_sha256']=hashlib.sha256((d/'guest-evidence.tar.gz').read_bytes()).hexdigest()
except Exception as error:
 r.update(result='INCOMPLETE_INSPECT_GUEST_BEFORE_RETRY',error=repr(error))
finally:
 for field,command in [('host_load_after',['uptime']),('host_swap_after',['swapinfo','-h'])]:
  try:r[field]=subprocess.check_output(command,text=True,timeout=15).strip()
  except Exception as error:r.setdefault('observation_errors',{})[field]=repr(error)
 save()
print(json.dumps(r,indent=2))
raise SystemExit(r['result']!='PASS')
