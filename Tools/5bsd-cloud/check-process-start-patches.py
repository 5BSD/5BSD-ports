#!/usr/bin/env python3.12
"""Check native process-start patches against pinned cached Kubernetes commits.
No fetching, compilation, guest access, package installation or runtime claims.
"""
import argparse,hashlib,json,os,re,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ('ports','cache','work'):p.add_argument('--'+n,type=Path,required=True)
a=p.parse_args();ports=a.ports.resolve();cache=a.cache.resolve();work=a.work.resolve()
if work.exists() or not all(x.is_relative_to('/usr/obj') for x in (ports,cache,work)):p.error('inputs and new work must be under /usr/obj')
os.umask(0o077);work.mkdir()
rel=Path('staging/src/k8s.io/component-base/metrics')
names=['processstarttime_others.go','processstarttime_freebsd.go','processstarttime_freebsd_nocgo.go','processstarttime_freebsd_test.go']
r={'result':'RUNNING','scope':'patch consistency and application to exact cached commit sources only','ports':{},'compilation':'NOT_RUN','runtime':'NOT_RUN'}
def sha(b):return hashlib.sha256(b).hexdigest()
def run(cmd,**kw):return subprocess.run(cmd,capture_output=True,**kw)
def save():(work/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
try:
 baseline=None;outputs=None
 for name,repo in [('kubernetes-control-plane','kubelet'),('kubelet','kubelet'),('kube-proxy','kube-proxy'),('kubeadm','kubeadm')]:
  port=ports/'sysutils'/name;makefile=(port/'Makefile').read_text()
  pin=re.search(r'^GH_TAGNAME=\s*([0-9a-f]{40})$',makefile,re.M)[1]
  assert 'CGO_ENABLED=1' in makefile,'native ABI helper requires cgo'
  revision=int(re.search(r'^PORTREVISION=\s*(\d+)$',makefile,re.M)[1])
  git=['git','--git-dir='+str(cache/(repo+'.git'))]
  z=run(git+['rev-parse',pin+'^{commit}']);assert z.returncode==0 and z.stdout.decode().strip()==pin,'missing pinned commit'
  scratch=work/name;(scratch/rel).mkdir(parents=True)
  z=run(git+['show',pin+':'+str(rel/names[0])]);assert z.returncode==0,'missing original source'
  (scratch/rel/names[0]).write_bytes(z.stdout)
  item={'commit':pin,'port_revision':revision,'original_sha256':sha(z.stdout),'patches':{}}
  for filename in names[1:]:
   assert run(git+['cat-file','-e',pin+':'+str(rel/filename)]).returncode!=0,'upstream now has native file; rebase required'
  for filename in names:
   patchname='patch-'+str(rel/filename).replace('/','_');patch=port/'files'/patchname
   item['patches'][patchname]=sha(patch.read_bytes())
   z=run(['patch','--batch','-p0','-i',str(patch)],cwd=scratch)
   with (work/(name+'.log')).open('ab') as log:log.write(z.stdout+z.stderr)
   assert z.returncode==0,'patch application failed: '+name+'/'+patchname
  output={f:sha((scratch/rel/f).read_bytes()) for f in names}
  if baseline is None:baseline=item['patches'];outputs=output
  else:
   assert baseline==item['patches'],'shared patches differ: '+name
   assert outputs==output,'resulting implementations differ: '+name
  item.update(result='PASS',resulting_source_sha256=output);r['ports'][name]=item;save()
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
