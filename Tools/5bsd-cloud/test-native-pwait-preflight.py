#!/usr/bin/env python3.12
"""Exercise the runner's actual pwait preflight and exited-child semantics."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--runner',type=Path,required=True)
p.add_argument('--work',type=Path,required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new /usr/obj work required')
w.mkdir(mode=0o700);source=a.runner.read_text()
block=next(x.value for x in ast.walk(ast.parse(source)) if isinstance(x,ast.Constant) and isinstance(x.value,str) and x.value.startswith('command -v pwait'))
rows=[]
for name,stub,expected in [('real_exit_notification','',0),('missing_notification','pwait() { return 0; }\n',1),('wrong_exit_notification','pwait() { echo "$2: exited with status 1."; }\n',1)]:
 script='set -eu\ntrap \'wait || :\' EXIT\n'+stub+block
 r=subprocess.run(['sh','-s'],input=script,text=True,capture_output=True,timeout=15)
 if r.returncode!=expected:raise AssertionError((name,r.returncode,r.stderr))
 rows.append({'case':name,'exit':r.returncode,'result':'PASS'})
pid=os.fork()
if pid==0:
 time.sleep(1)
 os._exit(0)
try:
 r=subprocess.run([shutil.which('pwait'),'-v',str(pid)],capture_output=True,text=True,timeout=15)
 if r.returncode or r.stdout.strip()!=f'{pid}: exited with status 0.':raise AssertionError('missing real exit event')
 os.kill(pid,0)
 rows.append({'case':'exited_unreaped_child_still_answers_kill_zero','result':'PASS'})
finally:
 os.waitpid(pid,0)
result={'result':'PASS','scope':'Host subprocess semantics and actual preflight shell; not guest service recovery','runner_sha256':hashlib.sha256(source.encode()).hexdigest(),'cases':rows}
(w/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
