#!/usr/bin/env python3.12
"""Exercise offline package selection rejection without guest installation."""
import argparse,hashlib,io,json,os,subprocess,sys,tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
os.umask(0o077);w.mkdir();(w/'test.py').write_bytes(Path(__file__).read_bytes());helper=Path(__file__).with_name('prepare-worker-package-set.py');results=[]
for case,message in [('hash','unverified package archive'),('abi','unexpected package ABI'),('missing','lacks dependencies'),('conflict','declare package conflicts')]:
 m={'name':'fixture','version':'1','origin':'test/fixture','abi':'FreeBSD:16:amd64'}
 if case=='abi':m['abi']='FreeBSD:15:amd64'
 if case=='missing':m['deps']={'missing':{'origin':'test/missing','version':'1'}}
 if case=='conflict':m['conflicts']=['fixture']
 archive=w/(case+'.pkg');data=json.dumps(m).encode()
 with tarfile.open(archive,'w') as t:
  i=tarfile.TarInfo('+COMPACT_MANIFEST');i.size=len(data);t.addfile(i,io.BytesIO(data))
 selection=w/(case+'.json');selection.write_text(json.dumps([{'archive':str(archive),'sha256':'0'*64 if case=='hash' else hashlib.sha256(archive.read_bytes()).hexdigest()}]))
 out=w/(case+'-output');z=subprocess.run([sys.executable,str(helper),'--selection',str(selection),'--work',str(out)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True);(w/(case+'.log')).write_text(z.stdout)
 results.append({'case':case,'pass':z.returncode!=0 and message in z.stdout and not out.exists()})
r={'result':'PASS' if all(x['pass'] for x in results) else 'FAIL','scope':'Negative selection guards only; no package installation or runtime qualification','helper_sha256':hashlib.sha256(helper.read_bytes()).hexdigest(),'cases':results};(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
