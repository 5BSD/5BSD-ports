#!/usr/bin/env python3.12
"""One-shot r16 CSI cross-ABI experiment; explicit --execute required."""
import argparse,hashlib,json,os,secrets,stat,subprocess,tempfile
from pathlib import Path
from adapters import ClusterAPI,CSICreate,pinned_ssh
from preflight import verify,CLUSTER,NODE
from lifecycle import run
from lab_api import Journal
from runtime_cleanup import WorkerVerifier
CP=Path('/usr/obj/5BSD-kubernetes-upstream/native-cp-image-transfer-20261202-r3')
WK=Path('/usr/obj/5BSD-kubernetes-upstream/worker-image-r16-export')
KEY=Path('/usr/obj/5BSD-kubernetes-upstream/worker-qualification-r1/worker_ssh')
BASE=Path('/usr/obj/5BSD-ports-k8s-integration-r2/Tools/5bsd-cloud/storage-recovery-owned')
CPB={'known_hosts':'0f687db422c5d2600bc558b60ede7029f8d33ffd9b1bc0cdcc6eb5f34baf9e54','id_ed25519':'9df1c7b98f11b90c2a14bb086e6d7c648a4d7ad8ccf35fe35e073fac7157c047'}
WKB={'known_hosts':'991987f0c4320ffac76447e1b12e461c62b2b8a87f1984776c3bf5b70ece914b','id_ed25519':CPB['id_ed25519']}
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work-root',type=Path,required=True);p.add_argument('--execute',action='store_true');a=p.parse_args()
 if not a.execute:raise RuntimeError('explicit --execute required')
 root=a.work_root
 if not root.is_absolute():raise RuntimeError('absolute work root required')
 st=root.lstat()
 if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode&0o077:raise RuntimeError('work root must be private and owned')
 api=ClusterAPI(CP,CLUSTER,binding=CPB,port=25441,user='root',kubeconfig='/usr/local/etc/kubernetes/admin.conf',key_path=KEY,sudo=False)
 def worker(cmd):return pinned_ssh(WK/'worker-known_hosts',KEY,WKB,'25443','root',cmd,None)
 def graph():
  script=BASE/'verify_r4_probes.py'
  if hashlib.sha256(script.read_bytes()).hexdigest()!='07ec70421bbe17337f672ec89b6fdbe91975109387b5afcecb1cf2d553627a32':raise RuntimeError('graph verifier pin mismatch')
  r=subprocess.run(['python3.12',str(script)],text=True,capture_output=True,timeout=120,check=True);return json.loads(r.stdout)
 def preflight():
  binding=verify(api,worker,graph,WKB)
  script='''set -eu
[ "$(sha256 -q /tmp/csi-r20-qual-r1/volume-control)" = 303c7950bc76e75edbd00dec49c8d5950636d180d409ebedb11a694bda4e453d ]
[ "$(sha256 -q /tmp/csi-r20-qual-r1/csi-driver-host-path)" = 5492f7b16a4412616dd72539d5f503707ba4c2487e40ed8fa07badfaf4752a7a ]
[ "$(sha256 -q /tmp/csi-r20-qual-r1/csi-node-driver-registrar-r2)" = 33603348a11dffc9d60666e9a53def87e82789d0f805c17ba2e1ee09ccdd7274 ]
[ -S /var/lib/kubelet/plugins/hostpath.csi.k8s.io/csi.sock ]
[ "$(cat /tmp/csi-r20-qual-r1/driver.pid)" = 6390 ]
[ "$(ps -p 6390 -o uid= | tr -d ' ')" = 0 ]
ps -p 6390 -o command= | grep -F '/tmp/csi-r20-qual-r1/csi-driver-host-path --drivername=hostpath.csi.k8s.io' >/dev/null
printf verified
'''
  if worker(['/bin/sh','-c',script])!='verified':raise RuntimeError('CSI daemon preflight failed')
  return dict(binding,csi_driver_sha256='5492f7b16a4412616dd72539d5f503707ba4c2487e40ed8fa07badfaf4752a7a',csi_pid=6390,source_sha256={n:hashlib.sha256((Path(__file__).resolve().parent/n).read_bytes()).hexdigest() for n in ('run_lab.py','adapters.py','preflight.py','lifecycle.py','owned.py','manifests.py')})
 path=Path(tempfile.mkdtemp(prefix='csi-cross-',dir=root));os.chmod(path,0o700);journal=Journal(path/'journal.jsonl');print('evidence directory:',path,flush=True)
 token=secrets.token_hex(12);driver=CSICreate(WK/'worker-known_hosts',KEY,WKB)
 def factory(e):return WorkerVerifier(WK/'worker-known_hosts',KEY,WKB,NODE,e)
 result={'result':'FAIL','scope':'r16 retained CSI volume; no data deletion'}
 try:result.update(run(journal,api,driver,token,preflight,factory))
 except Exception as e:result['error']=type(e).__name__+': '+str(e)
 finally:
  journal.close();fd=os.open(path/'result.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  try:
   data=(json.dumps(result,indent=2)+'\n').encode()
   while data:
    n=os.write(fd,data)
    if n<=0:raise OSError('short result write')
    data=data[n:]
   os.fsync(fd)
  finally:os.close(fd)
  print(json.dumps(result,indent=2),flush=True)
 return 0 if result['result']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
