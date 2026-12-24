#!/usr/bin/env python3.12
"""Explicit r16 disposable lab runner. No side effects without --execute."""
import argparse,hashlib,json,os,secrets,stat,subprocess,sys,tempfile
from pathlib import Path
from lab_api import API,Journal,pinned_ssh
from runtime_cleanup import WorkerVerifier
from storage_workload import Workload

ROOT=Path(__file__).resolve().parent
FIXTURE=ROOT/'proposed-lab-fixtures.json'
FIXTURE_HASH='8463958bb06fb59bef7dc6f4f3e010560a104974ba8da06afb10aa19da8ae729'
CP=Path('/usr/obj/5BSD-kubernetes-upstream/native-cp-image-transfer-20261202-r3')
WORKER=Path('/usr/obj/5BSD-kubernetes-upstream/worker-image-r16-export')
KEY=Path('/usr/obj/5BSD-kubernetes-upstream/worker-qualification-r1/worker_ssh')
CP_HOST='0f687db422c5d2600bc558b60ede7029f8d33ffd9b1bc0cdcc6eb5f34baf9e54'
WORKER_HOST='991987f0c4320ffac76447e1b12e461c62b2b8a87f1984776c3bf5b70ece914b'
CLUSTER='1d8a7c22-a67d-40c1-9091-b2bed0761ac2';NODE='5bsd-native-worker';NODE_UID='c7732114-c4ed-470c-a2fd-e759255862be';CIDR='10.245.1.0/24'
BASELINE={'r16-local-linux-v2':'e597eb4f-3f18-4728-abc0-995d20b35110','r16-local-native-v2':'1fb5fb6f-0ceb-4689-ade8-ad803cbf1dda'}
IMAGES=[('freebsd','7a6df689b11c7faa47fd8e4a1ee48a898da5dbcee7107a2178e1857e06402e74','localhost/5bsd-r16-native@sha256:ea21dcf744d640ec861110001a00579822eb60b67d04d720bca59068abd99515'),('linux','0d07263a90a639446854dd87b561e654402207317feacb76a4711b0f9ca07771','localhost/5bsd-r16-linux@sha256:0acfacc1a5f92e17496c3a820496889f3016a27e60100e4458a4f34f26178406')]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def baseline(api):
 for name,uid in BASELINE.items():
  obj=api.get('Pod','default',name);m=obj.get('metadata',{});s=obj.get('status',{})
  if m.get('uid')!=uid or obj.get('spec',{}).get('nodeName')!=NODE or s.get('phase')!='Running':raise RuntimeError('existing workload identity changed: '+name)
def new_fixture(template):
 fixture=json.loads(json.dumps(template));objects=fixture['objects'];expect=fixture['runtime_expectations'];token=secrets.token_hex(12);prefix='storage-qual-'+token
 old_config=objects[0]['metadata']['name'];old_names=[x['metadata']['name'] for x in objects[1:]]
 objects[0]['metadata']['name']=prefix+'-config'
 for label,obj in zip(('native','linux'),objects[1:]):
  obj['metadata']['name']=prefix+'-'+label
  for volume in obj['spec']['volumes']:
   config=volume.get('configMap')
   if config and config.get('name')==old_config:config['name']=prefix+'-config'
 fixture['runtime_expectations']={obj['metadata']['name']:expect[old] for old,obj in zip(old_names,objects[1:])}
 return fixture

def write_synced(path,data):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  data=data.encode()
  while data:
   n=os.write(fd,data)
   if n<=0:raise OSError('short evidence write')
   data=data[n:]
  os.fsync(fd)
 finally:os.close(fd)

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--work-root',type=Path,required=True);mode=ap.add_mutually_exclusive_group(required=True);mode.add_argument('--execute',action='store_true');mode.add_argument('--resume-dir',type=Path);args=ap.parse_args()
 work_root=args.work_root
 if not work_root.is_absolute():raise RuntimeError('work root must be absolute')
 st=work_root.lstat()
 if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o077:raise RuntimeError('work root must be a private owned directory')
 if sha(FIXTURE)!=FIXTURE_HASH or sha(CP/'known_hosts')!=CP_HOST or sha(WORKER/'worker-known_hosts')!=WORKER_HOST:raise RuntimeError('fixture or host key pin mismatch')
 template=json.loads(FIXTURE.read_text());key_hash=sha(KEY)
 cp_binding={'known_hosts':CP_HOST,'id_ed25519':key_hash};worker_binding={'known_hosts':WORKER_HOST,'id_ed25519':key_hash}
 api=API(CP,CLUSTER,binding=cp_binding,port=25441,user='root',kubeconfig='/usr/local/etc/kubernetes/admin.conf',key_path=KEY,sudo=False)
 api.authenticate();node=api.get_node(NODE)
 if node.get('metadata',{}).get('uid')!=NODE_UID or node.get('spec',{}).get('podCIDR')!=CIDR or not any(x.get('type')=='InternalIP' and x.get('address')=='172.30.56.3' for x in node.get('status',{}).get('addresses',[])):raise RuntimeError('node identity mismatch')
 baseline(api)
 graph=subprocess.run(['python3.12',str(ROOT/'verify_r4_probes.py')],capture_output=True,text=True,timeout=60,check=True)
 if json.loads(graph.stdout).get('result')!='PASS':raise RuntimeError('source graph verification failed')
 def worker(command):return pinned_ssh(WORKER/'worker-known_hosts',KEY,worker_binding,'25443','root',command,None)
 identity=worker(['sh','-c','test -f /tests/5bsd-cloud-disposable && hostname']);addresses=worker(['/sbin/ifconfig','-a'])
 if identity.strip()!=NODE or 'inet 172.30.56.3 ' not in addresses:raise RuntimeError('worker transport identity mismatch')
 for osname,imgid,digest in IMAGES:
  v=json.loads(worker(['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock','inspecti',imgid]));status=v['status'];spec=v['info']['imageSpec']
  if status.get('id')!=imgid or digest not in status.get('repoDigests',[]) or spec.get('os')!=osname or spec.get('architecture')!='amd64' or spec.get('config',{}).get('Cmd')!=['/probe','serve']:raise RuntimeError('cached image mismatch: '+osname)
 if args.resume_dir:
  path=args.resume_dir
  if not path.is_absolute() or path.parent!=work_root or not path.name.startswith('storage-r16-run-'):raise RuntimeError('invalid resume directory')
  st=path.lstat()
  if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode & 0o077:raise RuntimeError('untrusted resume directory')
  preflight=json.loads((path/'preflight.json').read_text());snapshot=path/'fixtures.json'
  if preflight.get('template_sha256')!=FIXTURE_HASH or preflight.get('fixture_sha256')!=sha(snapshot):raise RuntimeError('resume fixture snapshot mismatch')
  fixtures=json.loads(snapshot.read_text());result_file=(path/'resume-result.json').open('x')
 else:
  fixtures=new_fixture(template);path=Path(tempfile.mkdtemp(prefix='storage-r16-run-',dir=work_root));os.chmod(path,0o700)
  snapshot=path/'fixtures.json';write_synced(snapshot,json.dumps(fixtures,indent=2)+'\n')
  write_synced(path/'preflight.json',json.dumps({'node_uid':NODE_UID,'cluster_uid':CLUSTER,'template_sha256':FIXTURE_HASH,'fixture_sha256':sha(snapshot),'graph':json.loads(graph.stdout)},indent=2)+'\n')
  result_file=(path/'result.json').open('x')
 objects=fixtures['objects'];expect=fixtures['runtime_expectations']
 journal=Journal(path/'journal.jsonl',resume=bool(args.resume_dir));print('evidence directory:',path,flush=True)
 factory=lambda e:WorkerVerifier(WORKER/'worker-known_hosts',KEY,worker_binding,NODE,e)
 work=Workload(api,journal,NODE,NODE_UID,CIDR,'172.30.56.3',NODE,worker_binding,factory,expect)
 report={'result':'FAIL','scope':'disposable r16 worker emptyDir and ConfigMap; not conformance'}
 try:
  report['cases']=work.resume(objects) if args.resume_dir else work.run(objects);baseline(api);report['result']='PASS'
 except Exception as e:
  report['error']=type(e).__name__+': '+str(e)
  try:baseline(api);report['baseline']='unchanged'
  except Exception as baseline_error:report['baseline_error']=str(baseline_error)
 finally:
  journal.close();result_file.write(json.dumps(report,indent=2)+'\n');result_file.flush();os.fsync(result_file.fileno());result_file.close();print(json.dumps(report,indent=2),flush=True)
 return 0 if report['result']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
