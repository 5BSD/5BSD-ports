#!/usr/bin/env python3.12
"""Validate or run a prepared native API fixture in the marked disposable worker."""
import argparse,hashlib,json,os,re,shlex,subprocess,tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ['work','bundle','control-plane','linux-cleanup-proof']:p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--worker','--guest',dest='worker',type=Path,required=True)
p.add_argument('--ssh-port',type=int,default=22241)
p.add_argument('--validate-only',action='store_true')
a=p.parse_args();w=a.work.resolve();bundle=a.bundle.resolve()
paths=[a.work,a.bundle,a.control_plane,a.worker,a.linux_cleanup_proof]
if not 1024<=a.ssh_port<=65535 or w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in paths):p.error('new work and all inputs under /usr/obj required')
os.umask(0o077);w.mkdir()
r={'result':'RUNNING','runtime_test':'NOT_RUN','scope':'isolated native API/etcd TLS, CRUD and API restart; not full control plane, controllers, scheduling, mixed workers, HA or conformance'}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
opts=['-o','BatchMode=yes','-o','ConnectTimeout=15','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-i',str(a.control_plane/'id_ed25519')]
ssh=['ssh']+opts+['-p',str(a.ssh_port),'root@127.0.0.1']
r['guest_directory']=str(a.worker);r['ssh_port']=a.ssh_port
def remote(args,timeout=60):
 z=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=timeout)
 if z.returncode:raise RuntimeError('guest command failed: '+z.stderr[-1500:])
 return z.stdout
transferred=False;started=False;guest='';controllers=False
save()
try:
 proof=json.loads((bundle/'result.json').read_text());assert proof['result']=='PREPARED' and proof['runtime_test']=='NOT_RUN'
 controllers=proof.get('controllers',False)
 r['controllers']=controllers
 if controllers:r['scope']='native API/etcd plus controller reconciliation and scheduler binding to a synthetic Node; no kubelet, real workload execution, worker join, HA or conformance'
 archive=bundle/'payload.tar.gz';assert sha(archive)==proof['payload_sha256']
 guest=proof['guest_directory'];assert re.fullmatch('/tmp/native-api-[a-z0-9-]{1,40}',guest)
 with tarfile.open(archive) as tar:
  members=tar.getmembers();assert len({x.name for x in members})==len(members)
  assert all(x.isfile() and '/' not in x.name and x.name not in ['.','..'] and not x.name.endswith('ca.key') for x in members)
  assert all(x.mode==0o600 and x.uid==x.gid==0 for x in members if x.name.endswith('.key'))
  for name,digest in proof['binaries'].items():assert hashlib.sha256(tar.extractfile(name).read()).hexdigest()==digest
  assert hashlib.sha256(tar.extractfile('guest-test.sh').read()).hexdigest()==proof['source_sha256']['guest-native-api.sh']
  r['payload_unpacked_bytes']=sum(x.size for x in members)
 for name in ['server','admin','etcd-client']+(['kube-controller-manager','kube-scheduler','front-proxy-client','front-proxy-ca'] if controllers else []):
  z=subprocess.run(['openssl','x509','-in',str(bundle/'payload'/(name+'.crt')),'-checkend','1800','-noout'],capture_output=True,text=True)
  assert z.returncode==0,'certificate expiry too near: '+name
 r['bundle_sha256']=proof['payload_sha256'];r['binaries']=proof['binaries'];r['bundle_validation']='PASS';save()
 if a.validate_only:r['result']='VALIDATED_ONLY'
 else:
  cleanup=json.loads(a.linux_cleanup_proof.read_text())
  r['existing_linux_fixture_cleanup']=cleanup['result']
  r['existing_linux_fixture_cleanup_proof']=str(a.linux_cleanup_proof)
  r['isolation']='Fresh private etcd database and loopback API; no requests to or changes in existing Linux cluster'
  save()
  remote(['test','-f','/tests/5bsd-cloud-disposable']);assert remote(['id','-u']).strip()=='0'
  assert remote(['sysctl','-n','hw.ncpu']).strip()=='2'
  free=int(remote(['sh','-c',"df -kP /tmp | awk 'NR == 2 {print $4}'"]).strip())*1024
  assert free>=r['payload_unpacked_bytes']+768*1024*1024,'insufficient guest disk headroom'
  listeners=remote(['sh','-c',"sockstat -4l -P tcp | awk '$6 ~ /:(16443|23793|23794|10257|10259)$/ {print}'"])
  assert not listeners.strip(),'test ports already occupied'
  command='test -f /tests/5bsd-cloud-disposable && test ! -e '+shlex.quote(guest)+' && umask 077 && mkdir '+shlex.quote(guest)+' && tar -xf - -C '+shlex.quote(guest)
  with archive.open('rb') as src,(w/'transfer.log').open('wb') as log:
   z=subprocess.run(ssh+[command],stdin=src,stdout=log,stderr=subprocess.STDOUT,timeout=180)
  assert z.returncode==0,'payload transfer failed'
  transferred=True;started=True;r['runtime_test']='RUNNING';save()
  with (w/'run.log').open('wb') as log:
   z=subprocess.run(ssh+[shlex.join(['/bin/sh',guest+'/guest-test.sh',guest])],stdout=log,stderr=subprocess.STDOUT,timeout=600)
  r['guest_exit_code']=z.returncode
  passes=[x.removeprefix('PASS ') for x in (w/'run.log').read_text().splitlines() if x.startswith('PASS ')]
  r['passed_checks']=passes
  expected=(['etcd-ready'] if json.loads((a.bundle/'result.json').read_text()).get('etcd_readiness_gate',False) else [])+['ready','unauth','create','verify','ready','verify']+(['controllers'] if controllers else [])+['delete']+(['namespace-finalized'] if controllers else [])+['servers-stopped']
  r['controller_checks']=[x.removeprefix('CHECK ') for x in (w/'run.log').read_text().splitlines() if x.startswith('CHECK ')]
  assert z.returncode==0 and passes==expected,'guest API checks failed'
  r.update(result='PASS',runtime_test='PASS')
except Exception as e:r.update(result='FAIL',error=str(e));r['runtime_test']='FAIL' if started else 'NOT_RUN'
finally:
 if transferred:
  try:
   (w/'cleanup.log').write_text(remote(['/bin/sh',guest+'/guest-test.sh',guest,'--cleanup'],timeout=90))
   r['cleanup']='PASS'
   for name in ['etcd.log','api-first.log','api-restarted.log']+(['controller.log','scheduler.log'] if controllers else []):
    z=subprocess.run(ssh+[shlex.join(['cat',guest+'/'+name])],capture_output=True,text=True,timeout=60)
    (w/name).write_text(z.stdout);(w/(name+'.stderr')).write_text(z.stderr)
    if z.returncode and r['result']=='PASS':raise RuntimeError('missing required server log: '+name)
   processes=remote(['sh','-c',"ps -axo command | awk -v prefix="+shlex.quote(guest+'/')+" 'index($0,prefix)==1 {print}'"])
   assert not processes.strip(),'fixture processes remain'
   assert not remote(['sh','-c',"sockstat -4l -P tcp | awk '$6 ~ /:(16443|23793|23794|10257|10259)$/ {print}'"]).strip(),'fixture listeners remain'
   r['processes_and_listeners_absent']=True
  except Exception as e:r.update(result='FAIL',cleanup_error=str(e))
 save()
print(json.dumps(r,indent=2));raise SystemExit(r['result'] not in ['PASS','VALIDATED_ONLY'])
