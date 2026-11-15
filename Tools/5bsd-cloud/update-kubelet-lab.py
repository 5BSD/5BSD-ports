#!/usr/bin/env python3.12
"""Install a staged kubelet only in the marked disposable worker, retaining its old binary."""
import argparse,hashlib,json,re,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--binary',type=Path,required=True)
p.add_argument('--label',required=True)
p.add_argument('--output',type=Path,required=True)
p.add_argument('--worker-port',type=int,default=22241)
p.add_argument('--prepare-only',action='store_true',help='Write the replacement script without contacting a guest')
p.add_argument('--reuse-staged',action='store_true',help='Reuse a completed transfer only if its guest hash matches the local binary')
a=p.parse_args();cp=a.control_plane.resolve();w=a.worker.resolve();out=a.output.resolve()
if not all(x.is_relative_to('/usr/obj') for x in [cp,w,a.binary.resolve(),out]) or out.exists() or not re.fullmatch('[a-z0-9-]+',a.label):p.error('use lab paths, a new output and simple label')
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(w/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',str(a.worker_port),'root@127.0.0.1']
if not 1024 <= a.worker_port <= 65535:p.error('unprivileged worker SSH port required')
backup='/root/kubelet-before-'+a.label
terminal='/root/kubelet-update-'+a.label+'.result'
apply_script='''#!/bin/sh
set -eu
test -f /tests/5bsd-cloud-disposable
backup=BACKUP
terminal=TERMINAL
test ! -e "$backup"
test ! -e "$terminal"
test -f /tmp/kubelet-staged
service kubelet onestatus
cp -p /usr/local/bin/kubelet "$backup"
rollback() {
 trap - EXIT HUP INT TERM
 if [ "$replaced" = yes ]; then
  if service kubelet onestatus; then
   service kubelet stop || { echo ROLLBACK_STOP_FAILED > "$terminal"; exit 1; }
  fi
  cp -p "$backup" /usr/local/bin/kubelet.rollback
  mv -f /usr/local/bin/kubelet.rollback /usr/local/bin/kubelet
 fi
 if service kubelet onestatus || service kubelet start; then
  echo ROLLED_BACK > "$terminal"
 else
  echo ROLLBACK_START_FAILED > "$terminal"
 fi
 exit 1
}
replaced=no
trap rollback EXIT HUP INT TERM
service kubelet stop
install -m 0555 /tmp/kubelet-staged /usr/local/bin/kubelet.candidate
mv -f /usr/local/bin/kubelet.candidate /usr/local/bin/kubelet
replaced=yes
service kubelet start
service kubelet onestatus
trap - EXIT HUP INT TERM
echo STARTED > "$terminal"
'''.replace('BACKUP',shlex.quote(backup)).replace('TERMINAL',shlex.quote(terminal))
Path(str(out)+'.apply.sh').write_text(apply_script)
if a.prepare_only:
 out.write_text(json.dumps({'result':'PREPARED; no guest contact','apply_script':str(out)+'.apply.sh'},indent=2)+'\n')
 raise SystemExit(0)
record={'scope':'disposable worker kubelet update; no host upgrade','steps':[]}
def run(args):
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=180)
 record['steps'].append({'args':args,'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
 out.write_text(json.dumps(record,indent=2)+'\n')
 if r.returncode:raise RuntimeError(r.stderr[-2000:])
 return r.stdout
try:
 run(['test','-f','/tests/5bsd-cloud-disposable'])
 run(['test','!','-e',backup])
 record['before_sha256']=run(['sha256','-q','/usr/local/bin/kubelet']).strip()
 record['staged_sha256']=hashlib.file_digest(a.binary.open('rb'),'sha256').hexdigest()
 if not a.reuse_staged:
  with a.binary.open('rb') as f:
   r=subprocess.run(ssh[:1]+['-C']+ssh[1:]+['cat > /tmp/kubelet-staged'],stdin=f,capture_output=True,timeout=300)
   if r.returncode:raise RuntimeError('binary transfer failed')
 assert run(['sha256','-q','/tmp/kubelet-staged']).strip()==record['staged_sha256']
 run(['sh','-c',apply_script])
 record['installed_sha256']=run(['sha256','-q','/usr/local/bin/kubelet']).strip()
 if record['installed_sha256']!=record['staged_sha256']:raise RuntimeError('installed binary hash mismatch')
 record['result']='STARTED; API and workload checks still required'
except subprocess.TimeoutExpired as e:record.update(result='OBSERVATION_TIMEOUT; inspect guest terminal record before any retry',terminal=terminal,error=str(e))
except Exception as e:record.update(result='FAIL',error=str(e))
out.write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record,indent=2))
raise SystemExit(record['result']!='STARTED; API and workload checks still required')
