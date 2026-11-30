#!/usr/bin/env python3.12
"""Update only the marked disposable worker's kubelet/CRI-O/ocijail, retaining rollback binaries."""
import argparse,hashlib,json,re,shlex,subprocess,tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','ports','control-plane','worker']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--label',required=True)
p.add_argument('--kubelet-build-report',type=Path,help='verified fresh kubelet build report, overriding the legacy stage path')
p.add_argument('--crio-build-report',type=Path,help='verified fresh CRI-O build report, overriding the legacy stage path')
p.add_argument('--ocijail-build-report',type=Path,help='verified fresh ocijail package/build report, overriding the legacy stage path')
p.add_argument('--guest-preflight-only',action='store_true',help='verify artifact/guest disk headroom without transferring or changing guest binaries/services')
p.add_argument('--prepare-only',action='store_true',help='prepare and hash the local payload without contacting or modifying a guest')
a=p.parse_args();work=a.work.resolve()
if a.prepare_only and a.guest_preflight_only:p.error('choose one preflight mode')
if not all(x.resolve().is_relative_to('/usr/obj') for x in [work,a.ports,a.control_plane,a.worker]) or work.exists() or not re.fullmatch('[a-z0-9-]+',a.label):p.error('use /usr/obj lab paths, new work directory and simple label')
work.mkdir(mode=0o700);guest='/tmp/resource-stack-'+a.label;backup='/root/resource-stack-before-'+a.label
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.control_plane/'id_ed25519'),'-p','22241','root@127.0.0.1']
record={'scope':'disposable worker application-stack update; no host update','hashes':{},'steps':[]}
def save(): (work/'result.json').write_text(json.dumps(record,indent=2)+'\n')
def run(command,timeout=120):
 r=subprocess.run(ssh+[command],capture_output=True,text=True,timeout=timeout)
 record['steps'].append({'command':command,'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr});save()
 if r.returncode:raise RuntimeError(r.stderr[-2000:])
 return r.stdout
try:
 files={name:a.ports/'sysutils'/port/'work/stage/usr/local/bin'/name for name,port in [('kubelet','kubelet'),('crio','cri-o'),('ocijail','ocijail')]}
 for name,proof_path in [('kubelet',a.kubelet_build_report),('crio',a.crio_build_report),('ocijail',a.ocijail_build_report)]:
  if proof_path is None:continue
  proof_path=proof_path.resolve()
  if not proof_path.is_relative_to('/usr/obj'):raise RuntimeError('build report must be under /usr/obj')
  proof=json.loads(proof_path.read_text())
  if proof.get('result')!='PASS':raise RuntimeError(name+' build report is not PASS')
  if name in ('kubelet','crio'):
   if proof.get('production_rebuild')!='PASS' or proof.get('stage')!='PASS' or proof.get('check_plist')!='PASS':raise RuntimeError(name+' production rebuild/stage/plist not verified')
   path=Path(proof['stage_binary']).resolve();digest=proof['stage_binary_sha256']
  else:
   if proof.get('package_payload_matches_stage') is not True or proof.get('check_plist')!='PASS':raise RuntimeError('ocijail package/stage not verified')
   path=Path(proof['binary']).resolve();digest=proof['binary_sha256']
  if path.name!=name or not path.is_relative_to('/usr/obj') or not re.fullmatch('[0-9a-f]{64}',digest):raise RuntimeError('invalid build artifact identity')
  if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise RuntimeError(name+' build artifact hash mismatch')
  files[name]=path
  record.setdefault('build_reports',{})[name]={'path':str(proof_path),'sha256':hashlib.sha256(proof_path.read_bytes()).hexdigest(),'artifact':str(path)}
 for name,path in files.items():record['hashes'][name]=hashlib.sha256(path.read_bytes()).hexdigest()
 with tarfile.open(work/'stack.tar.gz','w:gz') as t:
  for name,path in files.items():t.add(path,arcname=name)
 if a.prepare_only:
  record.update(result='PREPARED; no guest contact or changes',payload_sha256=hashlib.sha256((work/'stack.tar.gz').read_bytes()).hexdigest())
  save();print(json.dumps(record,indent=2));raise SystemExit(0)
 run('test -f /tests/5bsd-cloud-disposable && test -x /usr/local/etc/rc.d/crio && test -x /usr/local/etc/rc.d/kubelet && test ! -e '+shlex.quote(backup))
 # Reserve space before transferring or backing up: temporary deployment
 # copies must not push this small fixture into kubelet DiskPressure eviction.
 installed_sizes=[int(x) for x in run('stat -f %z /usr/local/bin/kubelet /usr/local/bin/crio /usr/local/bin/ocijail').splitlines()]
 if len(installed_sizes)!=3 or any(x<=0 for x in installed_sizes):raise RuntimeError('invalid installed binary sizes')
 staged_sizes=[path.stat().st_size for path in files.values()]
 allocations={'/tmp':sum(staged_sizes),'/root':sum(installed_sizes),'/usr/local/bin':max(staged_sizes)}
 capacity={}
 for directory,needed in allocations.items():
  lines=run(shlex.join(['df','-Pk',directory])).splitlines()
  if len(lines)!=2:raise RuntimeError('unexpected guest df format')
  fields=lines[1].split()
  if len(fields)!=6:raise RuntimeError('unexpected guest df columns')
  filesystem=fields[0];total=int(fields[1])*1024;available=int(fields[3])*1024
  item=capacity.setdefault(filesystem,{'capacity_bytes':total,'available_bytes':available,'deployment_bytes':0,'reserve_bytes':(total+4)//5})
  item['available_bytes']=min(item['available_bytes'],available)
  item['deployment_bytes']+=needed
 record['disk_capacity_preflight']=capacity;save()
 for filesystem,item in capacity.items():
  if item['available_bytes']-item['deployment_bytes']<item['reserve_bytes']:
   raise RuntimeError('insufficient deployment headroom on '+filesystem+'; archive obsolete lab copies before retrying; no binaries or services changed')
 if a.guest_preflight_only:
  record['result']='PREFLIGHT_PASS; no guest binaries/services changed';save();print(json.dumps(record,indent=2));raise SystemExit(0)
 run('mkdir '+shlex.quote(guest))
 with (work/'stack.tar.gz').open('rb') as inp:
  r=subprocess.run(ssh+['tar -xzf - -C '+shlex.quote(guest)],stdin=inp,capture_output=True,timeout=300)
 if r.returncode:raise RuntimeError('stack transfer: '+r.stderr.decode())
 for name,digest in record['hashes'].items():
  if run('sha256 -q '+shlex.quote(guest+'/'+name)).strip()!=digest:raise RuntimeError('staged digest mismatch: '+name)
 features=json.loads(run(shlex.quote(guest+'/ocijail')+' features'))
 if features.get('annotations',{}).get('io.5bsd.resources.rss.max')!='1':raise RuntimeError('candidate runtime lacks RSS feature')
 script='''#!/bin/sh
set -eu
[ -f /tests/5bsd-cloud-disposable ]
mkdir BACKUP
for name in kubelet crio ocijail; do cp -p /usr/local/bin/$name BACKUP/$name; done
sha256 -r BACKUP/kubelet BACKUP/crio BACKUP/ocijail
changed=0
rollback() {
 rc=$?
 if [ "$rc" != 0 ]; then
  echo STACK_UPDATE_FAILED
  if [ "$changed" = 1 ]; then
   service kubelet stop || true
   service crio stop || true
   for name in ocijail crio kubelet; do install -m 0555 BACKUP/$name /usr/local/bin/$name || true; done
  fi
  service crio start || true
  service kubelet start || true
 fi
 exit "$rc"
}
trap rollback EXIT
service kubelet stop
service crio stop
changed=1
for name in ocijail crio kubelet; do install -m 0555 GUEST/$name /usr/local/bin/$name; done
service crio start
service crio onestatus
# A live CRI-O process can still be restoring containers. Wait for its RPC API.
n=0
until crictl --runtime-endpoint unix:///var/run/crio/crio.sock info >/dev/null 2>&1; do
 n=$((n + 1))
 [ "$n" -lt 60 ] || exit 1
 sleep 2
done
service kubelet start
service kubelet onestatus
sha256 -r /usr/local/bin/ocijail /usr/local/bin/crio /usr/local/bin/kubelet
echo STACK_UPDATE_STARTED
'''.replace('BACKUP',shlex.quote(backup)).replace('GUEST',shlex.quote(guest))
 (work/'apply.sh').write_text(script)
 r=subprocess.run(ssh+['sh -s'],input=script,capture_output=True,text=True,timeout=300)
 (work/'apply.log').write_text(r.stdout+r.stderr)
 if r.returncode or 'STACK_UPDATE_STARTED' not in r.stdout:raise RuntimeError('guest apply failed; inspect apply.log and backup before retrying')
 for name,digest in record['hashes'].items():
  if run('sha256 -q /usr/local/bin/'+name).strip()!=digest:raise RuntimeError('installed digest mismatch: '+name)
 # Installed hashes and retained host archive/guest backup make transfer scratch redundant.
 run('rm -rf -- '+shlex.quote(guest))
 record['result']='STARTED; CRI/API/workload qualification still required'
except Exception as e:record.update(result='FAIL',error=str(e))
save();print(json.dumps(record,indent=2));raise SystemExit(record['result']=='FAIL')
