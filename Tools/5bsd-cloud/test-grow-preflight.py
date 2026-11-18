#!/usr/bin/env python3.12
"""Exercise generated guest growth guards with stub services and disk tools."""
import argparse,ast,json,os,subprocess,sys
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);a=p.parse_args()
w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new /usr/obj work directory required')
w.mkdir(mode=0o700)
source=Path(__file__).with_name('grow-worker-lab.py')
tree=ast.parse(source.read_text())
scripts=[ast.literal_eval(n.args[1]) for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='remote' and len(n.args)>1 and isinstance(n.args[0],ast.Constant) and n.args[0].value=='partition-before']
assert len(scripts)==1
marker=w/'marker';marker.touch();service=w/'growfs_postboot';service.write_text('#!/bin/sh\nexit 0\n');service.chmod(0o500)
script=scripts[0].replace('/tests/5bsd-cloud-disposable',str(marker)).replace('/etc/rc.d/growfs_postboot',str(service))
(w/'preflight.sh').write_text(script)
subprocess.run(['sh','-n',str(w/'preflight.sh')],check=True)
stub='''#!/usr/bin/env python3.12
import os,sys
from pathlib import Path
name=Path(sys.argv[0]).name
with open(os.environ['RECORD'],'a') as f:f.write(name+' '+' '.join(sys.argv[1:])+'\\n')
mode=os.environ['MODE']
if name=='service':sys.exit(0 if sys.argv[1:]==['growfs_postboot','enabled'] and mode=='automatic' else 1)
if name=='lockf':sys.exit(1 if mode=='locked' else 0)
if name=='pgrep':sys.exit(0 if mode=='active' else 1)
if name=='gpart':print('GPT 128\\n1 freebsd-boot 40 1024\\n2 freebsd-ufs 1064 100000');sys.exit(0)
sys.exit(99)
'''
for name in ['service','lockf','pgrep','gpart']:
 f=w/name;f.write_text(stub);f.chmod(0o500)
r={'result':'RUNNING','scope':'Generated preflight with stub service/disk tools; no guest or host disk modification','checks':[]}
try:
 for mode in ['automatic','locked','active','disabled']:
  record=w/(mode+'.calls');env=dict(os.environ,PATH=str(w)+':'+os.environ['PATH'],MODE=mode,RECORD=str(record))
  z=subprocess.run(['sh',str(w/'preflight.sh')],env=env,capture_output=True,text=True,timeout=30)
  (w/(mode+'.stdout')).write_text(z.stdout);(w/(mode+'.stderr')).write_text(z.stderr)
  calls=record.read_text().splitlines()
  assert (z.returncode==0)==(mode=='disabled'),(mode,z.returncode)
  assert any(c.startswith('gpart ') for c in calls)==(mode=='disabled'),(mode,calls)
  r['checks'].append({'mode':mode,'exit':z.returncode,'disk_query_reached':mode=='disabled'})
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=str(e))
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(r['result']);sys.exit(r['result']!='PASS')
