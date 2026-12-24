#!/usr/bin/env python3.12
"""Repackage CRI-O against an isolated snapshot of real guest-installed packages.

Does not install dependencies on the host or replace fresh-build qualification.
"""
import argparse,hashlib,json,os,shutil,subprocess
from pathlib import Path
from package_runtime_dependencies import check_runtime_dependencies
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--ports',type=Path,required=True);p.add_argument('--database',type=Path,required=True);p.add_argument('--package-set',type=Path,required=True);p.add_argument('--work',type=Path,required=True);a=p.parse_args()
w=a.work.resolve();db=a.database.resolve();ports=a.ports.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w,db,ports,a.package_set.resolve())) or not (db/'local.sqlite').is_file():p.error('new work and private installed-package DB snapshot under /usr/obj required')
def sha(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
proof=json.loads(a.package_set.read_text());expected={x['name']:x['version'] for x in proof['packages']}
env=dict(os.environ,PKG_DBDIR=str(db),INSTALL_AS_USER="true")
observed=subprocess.check_output(['/usr/local/sbin/pkg-static','query','-a','%n %v'],env=env,text=True)
installed=dict(line.split(' ',1) for line in observed.splitlines())
if installed!=expected:raise ValueError('database snapshot does not match selected installed package identities')
os.umask(0o077);w.mkdir();(w/'repackager.py').write_bytes(Path(__file__).read_bytes());(w/'package_runtime_dependencies.py').write_bytes(Path(__file__).with_name('package_runtime_dependencies.py').read_bytes());(w/'registry.txt').write_text(observed)
port=ports/'sysutils/cri-o';binary=port/'work/stage/usr/local/bin/crio';before=sha(binary)
r={'result':'RUNNING','scope':'Normal ports repackage using an isolated actual guest package registry; not host installation, fresh dependency build or runtime acceptance','database_sha256':sha(db/'local.sqlite'),'package_set_sha256':sha(a.package_set),'repackager_sha256':sha(Path(__file__)),'binary_before_sha256':before,'port_inputs':{str(x.relative_to(port)):sha(x) for x in [port/'Makefile',port/'distinfo',*sorted((port/'files').rglob('*'))] if x.is_file()}}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
try:
 archives=list((port/'work/pkg').glob('*.pkg'))
 if len(archives)!=1:raise ValueError('ambiguous existing package archive')
 shutil.copyfile(archives[0],w/'before.pkg');r['before_archive_sha256']=sha(w/'before.pkg')
 command=['nice','-n','20','make','-C',str(port),'NO_DEPENDS=yes','MAKE_JOBS_NUMBER=16','PKG_DBDIR='+str(db),'repackage'];r['command']=command;save()
 with (w/'repackage.log').open('wb') as log:subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
 if 'not registered' in (w/'repackage.log').read_text():raise ValueError('unregistered dependency warning persists')
 archive=archives[0];manifest=json.loads(subprocess.check_output(['tar','-xOf',str(archive),'+COMPACT_MANIFEST']))
 declarations=subprocess.check_output(['make','-C',str(port),'-V','RUN_DEPENDS'],text=True)
 checks=check_runtime_dependencies(declarations,manifest)
 if len(checks)!=4:raise ValueError('expected four CRI-O runtime dependency constraints')
 for item in checks:
  if installed[item['name']]!=item['version']:raise ValueError('manifest dependency differs from installed snapshot')
 payload=subprocess.check_output(['tar','-xOf',str(archive),'/usr/local/bin/crio'],stderr=subprocess.PIPE)
 if hashlib.sha256(payload).hexdigest()!=before or sha(binary)!=before:raise ValueError('CRI-O payload unexpectedly changed')
 shutil.copyfile(archive,w/archive.name)
 (w/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
 r.update(result='PACKAGE_METADATA_CORRECTED',runtime_dependencies=checks,package_path=str(w/archive.name),package_sha256=sha(w/archive.name),binary_after_sha256=sha(binary))
except Exception as error:r.update(result='FAIL',error=type(error).__name__+': '+str(error))
finally:save()
print(json.dumps({k:v for k,v in r.items() if k not in ['port_inputs']},indent=2));raise SystemExit(r['result']!='PACKAGE_METADATA_CORRECTED')
