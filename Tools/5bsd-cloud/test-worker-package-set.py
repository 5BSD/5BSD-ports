#!/usr/bin/env python3.12
"""Exercise offline package selection rejection without guest installation."""
import argparse,hashlib,importlib.util,io,json,os,subprocess,sys,tarfile
from pathlib import Path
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
r={'result':'PASS' if all(x['pass'] for x in results) else 'FAIL','scope':'Negative selection guards only; no package installation or runtime qualification','helper_sha256':hashlib.sha256(helper.read_bytes()).hexdigest(),'cases':results};(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
