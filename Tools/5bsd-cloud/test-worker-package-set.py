#!/usr/bin/env python3.12
"""Exercise offline package selection rejection without guest installation."""
import argparse,hashlib,importlib.util,io,json,os,subprocess,sys,tarfile
from pathlib import Path
from worker_package_build_provenance import port_inputs
from worker_packages import REQUIRED_PACKAGE_ORIGINS, verified_worker_packages
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
os.umask(0o077);w.mkdir();(w/'test.py').write_bytes(Path(__file__).read_bytes());helper=Path(__file__).with_name('prepare-worker-package-set.py');results=[]
ports=w/'ports';port=ports/'test/fixture';port.mkdir(parents=True);(port/'Makefile').write_text('PORTNAME= fixture\n')
fakebin=w/'bin';fakebin.mkdir();make=fakebin/'make';make.write_text('#!/bin/sh\ncase "$*" in *"-V PKGNAME"*) cat "$(dirname "$0")/pkgname";; *"-V RUN_DEPENDS"*) :;; *) exit 2;; esac\n');make.chmod(0o755);(fakebin/'pkgname').write_text('fixture-1\n')
for case,message in [('hash','unverified package archive'),('abi','unexpected package ABI'),('missing','lacks dependencies'),('conflict','declare package conflicts'),('stale','stale custom package fixture')]:
 m={'name':'fixture','version':'1','origin':'test/fixture','abi':'FreeBSD:16:amd64'}
 if case=='abi':m['abi']='FreeBSD:15:amd64'
 if case=='missing':m['deps']={'missing':{'origin':'test/missing','version':'1'}}
 if case=='conflict':m['conflicts']=['fixture']
 if case=='stale':(fakebin/'pkgname').write_text('fixture-2\n')
 archive=w/(case+'.pkg');data=json.dumps(m).encode()
 with tarfile.open(archive,'w') as t:
  i=tarfile.TarInfo('+COMPACT_MANIFEST');i.size=len(data);t.addfile(i,io.BytesIO(data))
 selection=w/(case+'.json');selection.write_text(json.dumps([{'archive':str(archive),'sha256':'0'*64 if case=='hash' else hashlib.sha256(archive.read_bytes()).hexdigest()}]))
 out=w/(case+'-output');z=subprocess.run([sys.executable,str(helper),'--ports',str(ports),'--selection',str(selection),'--work',str(out)],env={**os.environ,'PATH':str(fakebin)+os.pathsep+os.environ['PATH']},stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True);(w/(case+'.log')).write_text(z.stdout)
 results.append({'case':case,'pass':z.returncode!=0 and message in z.stdout and not out.exists()})
spec=importlib.util.spec_from_file_location('freshness',Path(__file__).with_name('worker_package_freshness.py'));fresh=importlib.util.module_from_spec(spec);spec.loader.exec_module(fresh)
env={**os.environ,'PATH':str(fakebin)+os.pathsep+os.environ['PATH']};(fakebin/'pkgname').write_text('fixture-1\n')
os.environ['PATH']=env['PATH']
current=fresh.check_port_package('fixture','1',port)
results.append({'case':'current-port-version-recorded','pass':current['pkgname']=='fixture-1' and current['check']=='VERSION_FRESHNESS_ONLY_NOT_BUILD_PROVENANCE' and len(current['port_input_sha256'])==64})
before=fresh.port_input_sha256(port);(port/'Makefile').write_text('PORTNAME= fixture\nPORTREVISION= 1\n');after=fresh.port_input_sha256(port)
results.append({'case':'port-input-hash-changes','pass':before!=after})
required_port=ports/'sysutils/cri-o';required_port.mkdir(parents=True);(required_port/'Makefile').write_text('PORTNAME= cri-o\n')
(fakebin/'pkgname').write_text('cri-o-1\n')
required_archive=w/'required-crio.pkg';manifest={'name':'cri-o','version':'1','origin':'sysutils/cri-o','abi':'FreeBSD:16:amd64'};data=json.dumps(manifest).encode()
with tarfile.open(required_archive,'w') as archive_tar:
 info=tarfile.TarInfo('+COMPACT_MANIFEST');info.size=len(data);archive_tar.addfile(info,io.BytesIO(data))
required_selection=w/'required-crio.json';required_selection.write_text(json.dumps([{'archive':str(required_archive),'sha256':hashlib.sha256(required_archive.read_bytes()).hexdigest()}]))
required_output=w/'required-crio-output';z=subprocess.run([sys.executable,str(helper),'--ports',str(ports),'--selection',str(required_selection),'--work',str(required_output)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True);(w/'required-crio.log').write_text(z.stdout)
results.append({'case':'required-current-port-build-report','pass':z.returncode!=0 and 'CRI-O selection requires a fresh build_report' in z.stdout and not required_output.exists()})
full_ports=w/'full-ports';full_builds=w/'full-builds';full_archives=w/'full-archives';full_ports.mkdir();full_builds.mkdir();full_archives.mkdir();full_selection=[]
full_bin=w/'full-bin';full_bin.mkdir();full_make=full_bin/'make';full_make.write_text('#!/usr/bin/env python3.12\nimport sys\nfrom pathlib import Path\np=Path(sys.argv[sys.argv.index("-C")+1])\nif sys.argv[-1]=="PKGNAME": print((p/"pkgname").read_text(),end="")\nelif sys.argv[-1]=="RUN_DEPENDS": print("")\n');full_make.chmod(0o755)
for name,origin in REQUIRED_PACKAGE_ORIGINS.items():
 port=full_ports/origin;port.mkdir(parents=True);(port/'Makefile').write_text('PORTNAME= '+name+'\n');(port/'pkgname').write_text(name+'-1\n')
 archive=full_archives/(name+'.pkg');manifest={'name':name,'version':'1','origin':origin,'abi':'FreeBSD:16:amd64','deps':{}};data=json.dumps(manifest).encode()
 with tarfile.open(archive,'w') as archive_tar:
  info=tarfile.TarInfo('+COMPACT_MANIFEST');info.size=len(data);archive_tar.addfile(info,io.BytesIO(data))
 build_dir=full_builds/name;build_dir.mkdir();builder=build_dir/'builder.py';builder.write_text('fixture builder '+name+'\n');build_report=build_dir/'result.json'
 record={'result':'PASS','port_inputs':port_inputs(port),'package_path':str(archive),'package_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'builder_sha256':hashlib.sha256(builder.read_bytes()).hexdigest()}
 if name=='cri-o':record.update({step:'PASS' for step in ('checksum','patch','stage','check-plist','package')});record['stage_binary_sha256']='b'*64
 if name=='cri-tools':record['result']='PASS_NATIVE_PACKAGE_LINUX_EXECUTION_AND_GUEST_RUNTIME_PENDING';record.pop('package_path');record.pop('package_sha256');record['package']={'path':str(archive),'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}
 build_report.write_text(json.dumps(record));full_selection.append({'archive':str(archive),'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'build_report':str(build_report)})
full_selection_path=w/'full-selection.json';full_selection_path.write_text(json.dumps(full_selection));full_output=w/'full-output'
env={**os.environ,'PATH':str(full_bin)+os.pathsep+os.environ['PATH']};z=subprocess.run([sys.executable,str(helper),'--ports',str(full_ports),'--selection',str(full_selection_path),'--work',str(full_output)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True);(w/'full-assembly.log').write_text(z.stdout)
full_pass=False
if z.returncode==0:
 try:
  paths,evidence=verified_worker_packages(full_output/'result.json');full_pass=len(paths)>=len(REQUIRED_PACKAGE_ORIGINS) and evidence['package_provenance_schema']==2
 except (ValueError,OSError,KeyError):full_pass=False
results.append({'case':'assembles-and-rechecks-all-eight-current-port-build-reports','pass':full_pass})
repeat_pass=False
if full_pass:
 first_report=json.loads((full_output/'result.json').read_text())
 repeated_output=w/'full-output-repeat'
 z=subprocess.run([sys.executable,str(helper),'--ports',str(full_ports),'--selection',str(full_selection_path),'--work',str(repeated_output)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True);(w/'full-assembly-repeat.log').write_text(z.stdout)
 if z.returncode==0:
  repeated_report=json.loads((repeated_output/'result.json').read_text())
  repeat_pass=(first_report.get('payload_sha256')==repeated_report.get('payload_sha256') and
               (full_output/'payload.tar').read_bytes()==(repeated_output/'payload.tar').read_bytes())
results.append({'case':'identical-package-selection-reproduces-payload-digest','pass':repeat_pass})
# The repeat above passes on unfixed headers whenever both runs fall in one
# second under one umask; the headers themselves are checked here (review 1 L9),
# red on any time-, owner- or mode-dependent field.
header_pass=False
if full_pass:
 import tarfile
 with tarfile.open(full_output/'payload.tar') as tar:
  members=tar.getmembers()
 header_pass=bool(members) and all(m.mtime==0 and m.uid==0 and m.gid==0 and m.uname=='root' and m.gname=='wheel' and
                                   m.mode==(0o555 if m.name.endswith('/pkg-static') else 0o644) for m in members)
results.append({'case':'payload-headers-carry-no-file-system-time-owner-or-mode','pass':header_pass})
r={'result':'PASS' if all(x['pass'] for x in results) else 'FAIL','scope':'Offline positive and negative package-set assembly/provenance validation only; no package installation or runtime qualification','helper_sha256':hashlib.sha256(helper.read_bytes()).hexdigest(),'cases':results};(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
