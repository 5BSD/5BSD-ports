#!/usr/bin/env python3.12
"""Prepare an explicit offline application package set for a disposable worker."""
import argparse,hashlib,importlib.util,json,os,re,shutil,subprocess,tarfile
from pathlib import Path
from package_runtime_dependencies import check_runtime_dependencies
from crio_build_provenance import verify_crio_build
from worker_package_build_provenance import verify_port_package_build
from worker_package_freshness import check_port_package, should_check_port
from worker_packages import REQUIRED_PACKAGE_ORIGINS
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ports',type=Path,default=Path('/usr/obj/5BSD-ports-kubernetes'));p.add_argument('--selection',type=Path,required=True);p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
def sha(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
selection=json.loads(a.selection.read_text());manifests={};archives={};selection_by_name={};build_provenance={}
for item in selection:
 path=Path(item['archive']).resolve()
 if not (path.is_relative_to('/usr/obj') or path.is_relative_to('/var/cache/pkg')) or sha(path)!=item['sha256']:raise ValueError('unverified package archive')
 m=json.loads(subprocess.check_output(['tar','-xOf',str(path),'+COMPACT_MANIFEST']))
 if m['abi'] not in ('FreeBSD:16:amd64','FreeBSD:16:*'):raise ValueError('unexpected package ABI')
 name=m['name']
 if not re.fullmatch('[A-Za-z0-9_+.-]+',name) or name in manifests:raise ValueError('duplicate/invalid package name')
 manifests[name]=m;archives[name]=(path,item['sha256']);selection_by_name[name]=item
helper=Path('/usr/src/tools/build/capimage/package_closure.py');spec=importlib.util.spec_from_file_location('closure',helper);c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c);c.require_dependencies(manifests.values());c.require_conflicts_absent(manifests.values())
runtime_checks={};port_freshness={}
ports=a.ports.resolve()
if not ports.is_relative_to('/usr/obj'):raise ValueError('ports tree must be under /usr/obj')
for name,m in manifests.items():
 required_origin=REQUIRED_PACKAGE_ORIGINS.get(name)
 if required_origin and m.get('origin')!=required_origin:raise ValueError(f'unexpected origin for required custom package {name}')
 if should_check_port(name,archives[name][0]):
  origin=required_origin or m['origin']
  port=(ports/origin).resolve()
  if not port.is_relative_to(ports) or not (port/'Makefile').is_file():raise ValueError('unavailable custom package port')
  port_freshness[name]=check_port_package(name,m['version'],port)
  declarations=subprocess.check_output(['make','-C',str(port),'-V','RUN_DEPENDS'],text=True)
  runtime_checks[name]=check_runtime_dependencies(declarations,m)
for name in REQUIRED_PACKAGE_ORIGINS:
 if name not in archives:raise ValueError('required worker package missing: '+name)
 item=selection_by_name[name]
 port=ports/REQUIRED_PACKAGE_ORIGINS[name]
 if name=='cri-o':
  build_provenance[name]=verify_crio_build(item,port)
 else:
  build_provenance[name]=verify_port_package_build(item,port)
order=[];pending=set(manifests)
while pending:
 ready=sorted(n for n in pending if set(manifests[n].get('deps',{}))<=set(order))
 if not ready:raise ValueError('cyclic package dependency set')
 order+=ready;pending.difference_update(ready)
os.umask(0o077);w.mkdir();payload=w/'payload';payload.mkdir();(w/'preparer.py').write_bytes(Path(__file__).read_bytes());(w/'package_runtime_dependencies.py').write_bytes(Path(__file__).with_name('package_runtime_dependencies.py').read_bytes());(w/'worker_package_freshness.py').write_bytes(Path(__file__).with_name('worker_package_freshness.py').read_bytes());records=[]
for n in order:
 src,digest=archives[n];dst=payload/(n+'.pkg');shutil.copyfile(src,dst)
 if sha(dst)!=digest:raise ValueError('archive changed during copy')
 records.append(dict(name=n,version=manifests[n]['version'],source=str(src),file=dst.name,sha256=digest))
bootstrap=Path('/usr/local/sbin/pkg-static');shutil.copyfile(bootstrap,payload/'pkg-static');(payload/'pkg-static').chmod(0o555)
report={'result':'OFFLINE_PACKAGE_SET_PREPARED','scope':'hash-pinned package dependency identities and ordered install payload; all eight required worker packages have current-port build reports bound to exact archive and source inputs; not authenticated repository, ABI or runtime qualification','ports_root':str(ports),'selection_sha256':sha(a.selection),'helper_sha256':sha(helper),'preparer_sha256':sha(Path(__file__)),'runtime_checker_sha256':sha(Path(__file__).with_name('package_runtime_dependencies.py')),'package_freshness_checker_sha256':sha(Path(__file__).with_name('worker_package_freshness.py')),'worker_build_provenance_checker_sha256':sha(Path(__file__).with_name('worker_package_build_provenance.py')),'bootstrap_sha256':sha(payload/'pkg-static'),'packages':records,'custom_port_runtime_dependencies':runtime_checks,'custom_port_package_freshness':port_freshness,'build_provenance':build_provenance,'provenance_checker_sha256':sha(Path(__file__).with_name('crio_build_provenance.py'))}
report['package_provenance_schema']=2
report['package_provenance']=[dict(name=n,version=manifests[n]['version'],origin=manifests[n].get('origin'),sha256=archives[n][1],source=str(archives[n][0]),binding=('CURRENT_PORT_BUILD_VERIFIED' if n in build_provenance else 'HASH_PINNED_EXISTING_ARCHIVE')) for n in order]
(payload/'archives.sha256').write_text(''.join(x['sha256']+'  '+x['file']+'\n' for x in records))
script='''#!/bin/sh
set -eu
cd /tmp/5bsd-worker-packages-r1
test -f /tests/5bsd-cloud-disposable
test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1
test ! -e /var/db/pkg/local.sqlite
'''
# Check all inputs before the first installation; never auto-retry this script.
script+='echo VERIFY_pkg_static\n'
script+='test "$(sha256 -q ./pkg-static)" = '+report['bootstrap_sha256']+'\n'
for x in records:script+='echo VERIFY_'+x['name']+'\n'+'test "$(sha256 -q ./'+x['file']+')" = '+x['sha256']+'\n'
for x in records:script+='echo INSTALL_'+x['name']+'\n'+'./pkg-static -o REPOS_DIR=/nonexistent add ./'+x['file']+'\n'
script+='./pkg-static query -a "%n %v"\n'
(payload/'install.sh').write_text(script);(payload/'install.sh').chmod(0o500)
(w/'manifests.json').write_text(json.dumps(manifests,indent=2)+'\n')
with tarfile.open(w/'payload.tar','w') as tar:
 for f in sorted(payload.iterdir()):
  # Every header field is fixed (E5-3 review 1 L9): owner, time and mode come
  # from no file system, so the same selection gives the same bytes at any time
  # and under any umask.
  info=tar.gettarinfo(str(f),arcname='5bsd-worker-packages-r1/'+f.name);info.uid=info.gid=0;info.uname='root';info.gname='wheel';info.mtime=0;info.mode=0o555 if f.name=='pkg-static' else 0o644
  with f.open('rb') as stream:tar.addfile(info,stream)
(w/'crio_build_provenance.py').write_bytes(Path(__file__).with_name('crio_build_provenance.py').read_bytes())
(w/'worker_package_build_provenance.py').write_bytes(Path(__file__).with_name('worker_package_build_provenance.py').read_bytes())
report['payload_sha256']=sha(w/'payload.tar');(w/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'result':report['result'],'packages':len(records)}))
