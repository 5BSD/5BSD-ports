#!/usr/bin/env python3.12
"""Reject changed or escaping image payloads before any image construction."""
import argparse,hashlib,json,os,subprocess,sys
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new /usr/obj work required')
os.umask(0o077);w.mkdir();(w/'test.py').write_bytes(Path(__file__).read_bytes())
builder=Path(__file__).with_name('build-matching-base-image.py')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
key=w/'id.pub';key.write_text('ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFixtureForRejectedInputsOnly\n')
results=[]
for case,expected in [('changed-file','base file bytes changed'),('changed-manifest','base evidence changed'),('escape','base parent escapes root'),('existing-output','work directory must be new')]:
    b=w/case;b.mkdir();root=b/'root';root.mkdir();d=root/'bin';d.mkdir();f=d/'fixture';f.write_text('original\n')
    manifest=b/'base.mtree';manifest.write_text('#mtree 2.0\n. type=dir uname=root gname=wheel mode=0755\n./bin/fixture type=file uname=root gname=wheel mode=0755\n')
    hashes=b/'files-sha256.json';hashes.write_text(json.dumps({'./bin/fixture':sha(f)}))
    (b/'result.json').write_text(json.dumps(dict(result='PREPARED_NOT_BOOTED',metalog_sha256=sha(manifest),payload_hashes_sha256=sha(hashes))))
    out=w/(case+'-output')
    if case=='changed-file':f.write_text('changed\n')
    if case=='changed-manifest':manifest.write_text(manifest.read_text()+'# modified\n')
    if case=='escape':
        external=w/'external';external.mkdir();(external/'fixture').write_text('original\n');f.unlink();d.rmdir();d.symlink_to(external)
    if case=='existing-output':out.mkdir();(out/'sentinel').write_text('keep\n')
    z=subprocess.run([sys.executable,str(builder),'--base',str(b),'--work',str(out),'--authorized-key',str(key),'--hostname','5bsd-fixture','--cluster-address','172.30.57.3/24'],text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    (w/(case+'.log')).write_text(z.stdout)
    ok=z.returncode!=0 and expected in z.stdout and (not out.exists() if case!='existing-output' else (out/'sentinel').read_text()=='keep\n')
    results.append({'case':case,'pass':ok})
r={'result':'PASS' if all(x['pass'] for x in results) else 'FAIL','builder_sha256':sha(builder),'scope':'Input rejection before image construction; not positive boot qualification','cases':results};(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
