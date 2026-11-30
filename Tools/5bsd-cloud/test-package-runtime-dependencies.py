#!/usr/bin/env python3.12
import argparse,hashlib,json,os,sys
from pathlib import Path
from package_runtime_dependencies import check_runtime_dependencies
p=argparse.ArgumentParser();p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
os.umask(0o077);w.mkdir();(w/'test.py').write_bytes(Path(__file__).read_bytes())
constraint='conmon>=2.2.1_11:sysutils/conmon';results=[]
for label,record,good in [('missing',None,False),('old',{'origin':'sysutils/conmon','version':'2.2.1_10'},False),('origin',{'origin':'other/conmon','version':'2.2.1_11'},False),('equal',{'origin':'sysutils/conmon','version':'2.2.1_11'},True),('newer',{'origin':'sysutils/conmon','version':'2.2.1_12'},True)]:
 try:
  check_runtime_dependencies(constraint,{'deps':{} if record is None else {'conmon':record}});accepted=True;error=None
 except ValueError as e:accepted=False;error=str(e)
 results.append({'case':label,'pass':accepted==good,'error':error})
helper=Path(__file__).with_name('package_runtime_dependencies.py');r={'result':'PASS' if all(x['pass'] for x in results) else 'FAIL','scope':'Package runtime dependency identity/minimum-version checks only','helper_sha256':hashlib.sha256(helper.read_bytes()).hexdigest(),'cases':results};(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
