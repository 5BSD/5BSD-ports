#!/usr/bin/env python3.12
"""Publish one verified OCI layout to the marked disposable registry, not a public registry."""
import argparse, hashlib, json, re, socket, subprocess, time, urllib.request, urllib.error
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ('work','control-plane','image'):p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--repository',required=True)
p.add_argument('--tag',required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w,a.control_plane,a.image)):p.error('new work and input paths under /usr/obj required')
if not re.fullmatch('5bsd/[a-z0-9-]+',a.repository) or not re.fullmatch('[a-z0-9][a-z0-9.-]{0,127}',a.tag):p.error('simple lab repository/tag required')
w.mkdir(mode=0o700);layout=a.image/'oci';index=json.loads((layout/'index.json').read_text());descriptor=index['manifests'][0]
if len(index['manifests'])!=1:p.error('one manifest required')
digest=descriptor['digest']
if not re.fullmatch('sha256:[0-9a-f]{64}',digest):p.error('invalid digest')
data=(layout/'blobs/sha256'/digest.split(':')[1]).read_bytes()
if hashlib.sha256(data).hexdigest()!=digest.split(':')[1]:p.error('manifest identity mismatch')
cp=a.control_plane;s=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p','22240']
r={'result':'RUNNING','scope':'private disposable registry upload only; not public publication or signature verification','manifest':digest};tunnel=None
try:
 subprocess.run(s+['tester@127.0.0.1','test -f /etc/5bsd-cloud-disposable'],check=True,timeout=120)
 with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
 with (w/'tunnel.log').open('w') as log:
  tunnel=subprocess.Popen(s+['-o','ExitOnForwardFailure=yes','-N','-L',f'127.0.0.1:{port}:127.0.0.1:5000','tester@127.0.0.1'],stdout=log,stderr=log)
  base=f'http://127.0.0.1:{port}'
  deadline=time.monotonic()+120
  while True:
   if tunnel.poll() is not None:raise RuntimeError('registry tunnel exited')
   try:
    with urllib.request.urlopen(base+'/v2/',timeout=3) as response:
     if response.status==200:break
   except (OSError,urllib.error.URLError):pass
   if time.monotonic()>deadline:raise RuntimeError('registry tunnel readiness not observed')
   time.sleep(1)
  try:
   with urllib.request.urlopen(base+'/v2/'+a.repository+'/manifests/'+a.tag,timeout=15):raise RuntimeError('tag already exists; refusing replacement')
  except urllib.error.HTTPError as error:
   if error.code!=404:raise
  cmd=['skopeo','copy','--preserve-digests','--dest-tls-verify=false','oci:'+str(layout)+':v1',f'docker://127.0.0.1:{port}/'+a.repository+':'+a.tag]
  with (w/'upload.log').open('w') as out:subprocess.run(cmd,check=True,stdout=out,stderr=subprocess.STDOUT,timeout=300)
  request=urllib.request.Request(base+'/v2/'+a.repository+'/manifests/'+a.tag,headers={'Accept':'application/vnd.oci.image.manifest.v1+json'})
  with urllib.request.urlopen(request,timeout=30) as response:stored=response.read()
  (w/'registry-manifest.json').write_bytes(stored)
  if hashlib.sha256(stored).hexdigest()!=digest.split(':')[1]:raise RuntimeError('registry digest mismatch')
  r.update(result='PASS',guest_reference='172.30.55.1:5000/'+a.repository+'@'+digest)
except Exception as error:r.update(result='FAIL',error=str(error))
finally:
 if tunnel is not None:
  tunnel.terminate()
  try:tunnel.wait(timeout=15)
  except subprocess.TimeoutExpired:tunnel.kill();tunnel.wait();r['tunnel_forced_kill']=True
 (w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
