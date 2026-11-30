#!/usr/bin/env python3.12
"""Prepare missing root-only lab helpers without replacing existing base libraries."""
import argparse,hashlib,json,os,re,shutil,subprocess,tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--base-root',type=Path,required=True)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--service-tools',action='store_true',help='prepare missing service/package commands in separate private library directories')
a=p.parse_args();base=a.base_root.resolve();w=a.work.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in [w,base]):p.error('new work and base root under /usr/obj required')
os.umask(0o077);w.mkdir();root=w/'root';root.mkdir()
r={'result':'RUNNING','scope':'experimental host-built lab command helpers with private libraries; not coherent base qualification','sources':{},'provided_by_base':[]}
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def copy(src,dst):
 dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst);dst.chmod(0o555);r['sources'][str(src)]=sha(src)
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
try:
 suffix='5bsd-cloud-service-tools' if a.service_tools else '5bsd-cloud-tools'
 binarydir=Path('usr/local/libexec')/suffix;libdir=Path('usr/local/lib')/suffix
 assert not (base/binarydir).exists() and not (base/libdir).exists(),'private tool directories already exist'
 names=['/bin/pwait','/usr/sbin/daemon','/usr/bin/limits','/usr/bin/env','/usr/sbin/service','/usr/local/sbin/pkg-static'] if a.service_tools else ['/usr/bin/id','/bin/timeout','/sbin/sha256','/usr/bin/openssl','/usr/bin/sockstat','/usr/bin/awk']
 for name in names:
  target=Path(name.lstrip('/'))
  if (base/target).exists() or (base/target).is_symlink():r['provided_by_base'].append(name);continue
  src=Path(name)
  if name in ('/usr/sbin/service','/usr/local/sbin/pkg-static'):
   copy(src,root/target)
   continue
  copy(src,root/binarydir/src.name)
  deps=subprocess.run(['ldd',str(src)],capture_output=True,text=True,check=True)
  for dep in re.findall(r'=> (/\S+)',deps.stdout):
   source=Path(dep);dest=root/libdir/source.name
   if dest.exists():assert sha(dest)==sha(source),'library basename collision'
   else:copy(source,dest)
  wrapper=root/target;wrapper.parent.mkdir(parents=True,exist_ok=True)
  wrapper.write_text('#!/bin/sh\nLD_LIBRARY_PATH=/'+str(libdir)+'\nexport LD_LIBRARY_PATH\nexec /'+str(binarydir/src.name)+' "$@"\n');wrapper.chmod(0o555)
 aliases=['/bin/'+n for n in ['cat','chmod','date','df','hostname','kill','mkdir','mv','ps','rm','sleep','test']]+['/sbin/sysctl','/usr/bin/tar']
 # Service extension does not repeat general aliases from prior tool deployments.
 if a.service_tools: aliases=['/bin/kenv']
 assert (base/'rescue/rescue').is_file()
 for name in aliases:
  target=Path(name.lstrip('/'))
  if (base/target).exists() or (base/target).is_symlink():r['provided_by_base'].append(name);continue
  dest=root/target;dest.parent.mkdir(parents=True,exist_ok=True);dest.symlink_to('/rescue/rescue')
 for d in [root]+[x for x in root.rglob('*') if x.is_dir() and not x.is_symlink()]:d.chmod(0o755)
 with tarfile.open(w/'tools.tar','w') as tar:
  for f in sorted(root.rglob('*')):
   if f.is_dir():continue
   info=tar.gettarinfo(str(f),arcname=str(f.relative_to(root)));info.uid=info.gid=0;info.uname=info.gname='root'
   if f.is_symlink():tar.addfile(info)
   else:
    with f.open('rb') as stream:tar.addfile(info,stream)
 r.update(result='PREPARED',service_tools=a.service_tools,archive_sha256=sha(w/'tools.tar'),paths=[str(f.relative_to(root)) for f in root.rglob('*') if f.is_file() or f.is_symlink()])
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps({'result':r['result'],'scope':r['scope'],'error':r.get('error')}));raise SystemExit(r['result']!='PREPARED')
