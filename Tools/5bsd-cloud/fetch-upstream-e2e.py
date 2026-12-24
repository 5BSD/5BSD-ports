#!/usr/bin/env python3.12
"""Fetch a pinned stock Linux Kubernetes e2e distribution; never execute it."""
import argparse,hashlib,json,os,subprocess,tarfile,shutil
from pathlib import Path
VERSION='v1.36.1'
URL='https://dl.k8s.io/'+VERSION+'/kubernetes-test-linux-amd64.tar.gz'
SHA512='3e9eefff44cbc43042310ea7238f6e7a14caf5ceb2678ab044459424901395b6f2ea1e1f2d0bf7ec02aec9a6b9ac89157b48bd78d8bd18cfe9e69b64bd5fd34c'
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
os.umask(0o077);w.mkdir(mode=0o700)
r={'result':'RUNNING','version':VERSION,'url':URL,'expected_sha512':SHA512,'scope':'Official Linux/amd64 test distribution verified against pinned upstream checksum; no signature or test execution claim','runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
try:
 assert shutil.disk_usage(w).free>=10*1024**3,'10 GiB free space required'
 checksum=w/'upstream.sha512';archive=w/'kubernetes-test-linux-amd64.tar.gz'
 for url,path in [(URL+'.sha512',checksum),(URL,archive)]:
  subprocess.run(['curl','--fail','--location','--silent','--show-error','--proto','=https','--proto-redir','=https','--connect-timeout','30','--max-time','600','--max-filesize',str(5*1024**3),'--output',str(path),url],check=True)
  if path==checksum:assert checksum.read_text().strip()==SHA512,'upstream checksum differs from maintained pin'
 with archive.open('rb') as f:actual=hashlib.file_digest(f,'sha512').hexdigest()
 r['actual_sha512']=actual;save();assert actual==SHA512,'archive hash mismatch'
 with tarfile.open(archive,'r:gz') as tar:
  members=tar.getmembers();(w/'members.json').write_text(json.dumps([m.name for m in members],indent=2)+'\n')
  r['binaries']={}
  for name in ('e2e.test','ginkgo'):
   matches=[m for m in members if m.name=='kubernetes/test/bin/'+name]
   assert len(matches)==1 and matches[0].isfile() and 0<matches[0].size<=2*1024**3,'unexpected binary member '+name
   member=matches[0];src=tar.extractfile(member);assert src is not None
   dest=w/name
   with src,dest.open('xb') as out:shutil.copyfileobj(src,out)
   assert dest.stat().st_size==member.size
   dest.chmod(0o700)
   with dest.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
   r['binaries'][name]={'path':str(dest),'sha256':digest,'bytes':member.size}
 r['result']='FETCH_VERIFIED_TESTS_NOT_RUN'
except Exception as e:r.update(result='FAIL',error=str(e))
save();print(json.dumps(r,indent=2));raise SystemExit(r['result']=='FAIL')
