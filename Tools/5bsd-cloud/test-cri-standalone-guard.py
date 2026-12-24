#!/usr/bin/env python3.12
"""Exercise the actual standalone pgrep guard's no-match and error handling."""
import argparse,ast,hashlib,json,os,subprocess
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--work',type=Path,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new /usr/obj work required')
os.umask(0o077);w.mkdir();source=Path(__file__).with_name('check-cri-sandbox-lab.py');tree=ast.parse(source.read_text());matches=[n.value.value for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='check_absent' for t in n.targets) and isinstance(n.value,ast.Constant)];assert len(matches)==1;guard=matches[0];stub=w/'pgrep';stub.write_text('#!/bin/sh\nexit "$PGREP_TEST_STATUS"\n');stub.chmod(0o500);results=[]
for status in [0,1,2,127]:
 z=subprocess.run(['/bin/sh','-c',guard],env=dict(os.environ,PATH=str(w)+':/bin:/usr/bin',PGREP_TEST_STATUS=str(status)),capture_output=True,text=True)
 results.append({'pgrep_exit':status,'guard_exit':z.returncode,'pass':(z.returncode==0)==(status==1)})
r={'result':'PASS' if all(x['pass'] for x in results) else 'FAIL','scope':'Actual standalone preflight guard accepts only pgrep no-match; not Kubernetes or service recovery qualification','runner_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'cases':results};(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');(w/'test.py').write_bytes(Path(__file__).read_bytes());print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
