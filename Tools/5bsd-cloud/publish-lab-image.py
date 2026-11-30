#!/usr/bin/env python3.12
"""Publish one verified OCI layout to the marked disposable registry, not a public registry."""
import argparse, hashlib, json, re, socket, subprocess, time, urllib.request, urllib.error
from pathlib import Path
from oci_lab_graph import verify_layout,copy_command,verify_registry_graph,INDEX,MANIFEST
p=argparse.ArgumentParser(description=__doc__)
for n in ('work','control-plane','image'):p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--repository',required=True)
p.add_argument('--tag',required=True)
p.add_argument('--mixed-index',action='store_true',help='require exactly FreeBSD+Linux same-arch OCI children')
p.add_argument('--expected-digest',help='externally reviewed root digest; required for mixed index')
a=p.parse_args();w=a.work.resolve()
if a.mixed_index and not a.expected_digest:p.error('mixed index requires external expected digest')
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w,a.control_plane,a.image)):p.error('new work and input paths under /usr/obj required')
if not re.fullmatch('5bsd/[a-z0-9-]+',a.repository) or not re.fullmatch('[a-z0-9][a-z0-9.-]{0,127}',a.tag):p.error('simple lab repository/tag required')
layout=a.image/'oci';graph=verify_layout(layout,a.expected_digest,mixed=a.mixed_index);digest=graph['root']['digest']
w.mkdir(mode=0o700)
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
  cmd=copy_command(layout,f'docker://127.0.0.1:{port}/'+a.repository+':'+a.tag,a.mixed_index)
  with (w/'upload.log').open('w') as out:subprocess.run(cmd,check=True,stdout=out,stderr=subprocess.STDOUT,timeout=300)
  readback=verify_registry_graph(base,a.repository,a.tag,graph,urllib.request.urlopen,w/'registry-manifest.json')
  if verify_layout(layout,digest,mixed=a.mixed_index)!=graph:raise RuntimeError('source graph changed during publication')
  r.update(verified_readback=readback,images=graph['images'],mixed_index=a.mixed_index)
  r.update(result='PASS',guest_reference='172.30.55.1:5000/'+a.repository+'@'+digest)
except Exception as error:r.update(result='FAIL',error=str(error))
finally:
 if tunnel is not None:
  tunnel.terminate()
  try:tunnel.wait(timeout=15)
  except subprocess.TimeoutExpired:tunnel.kill();tunnel.wait();r['tunnel_forced_kill']=True
 (w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
