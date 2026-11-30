#!/usr/bin/env python3.12
"""Exercise service probe command routing and rejection using an offline SSH stub."""
import argparse,json,os,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);a=p.parse_args()
w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
w.mkdir(mode=0o700);(w/'bin').mkdir();(w/'cp').mkdir()
stub=w/'bin/ssh'
stub.write_text('''#!/usr/local/bin/python3.12
import json,os,shlex,sys
args=sys.argv[1:]
assert args[args.index('-p')+1]=='22245'
assert 'StrictHostKeyChecking=yes' in args
cmd=shlex.split(args[-1]);assert cmd[cmd.index('-n')+1]=='matching-test'
with open(os.environ['FAKE_CALLS'],'a') as f:f.write(json.dumps(cmd)+'\\n')
if 'get' in cmd and 'services' in cmd:
 print(json.dumps({'items':[{'metadata':{'name':n},'spec':{'clusterIP':ip}} for n,ip in [('native-service','10.96.0.10'),('linux-service','10.96.0.11')]]}))
elif 'lookup' in cmd:
 assert cmd[-1]=='native-service.matching-test.svc.lab.example'
 print(json.dumps(['10.96.0.10']))
else:
 assert 'exec' in cmd and cmd[cmd.index('exec')+1] in ('native-probe','linux-probe')
 assert cmd[-1] in ('http://10.96.0.10/','http://10.96.0.11/')
 system='freebsd' if cmd[-1]=='http://10.96.0.10/' else 'linux'
 print(json.dumps({'os':'wrong' if os.environ.get('FAKE_BAD_OS') else system,'uid':1000}))
''');stub.chmod(0o755)
helper=Path(__file__).with_name('check-probe-services.py')
base=['/usr/local/bin/python3.12',str(helper),'--control-plane',str(w/'cp'),'--ssh-port','22245','--namespace','matching-test','--cluster-domain','lab.example']
env=dict(os.environ,PATH=str(w/'bin')+':'+os.environ['PATH'],FAKE_CALLS=str(w/'calls.jsonl'))
for name,bad in [('routing',False),('wrong-os',True)]:
 out=w/(name+'.json');local=env.copy()
 if bad:local['FAKE_BAD_OS']='1'
 r=subprocess.run(base+['--output',str(out)],env=local,capture_output=True,text=True)
 (w/(name+'.stdout')).write_text(r.stdout);(w/(name+'.stderr')).write_text(r.stderr)
 report=json.loads(out.read_text());assert len(report['cases'])==6
 assert r.returncode==(1 if bad else 0) and report['result']==('FAIL' if bad else 'PASS')
 assert report['ssh_port']==22245 and report['namespace']=='matching-test' and report['cluster_domain']=='lab.example'
prior=(w/'calls.jsonl').read_bytes()
for name,value in [('--ssh-port','0'),('--namespace','bad/name'),('--cluster-domain','bad..domain')]:
 out=w/'must-not-exist.json'
 r=subprocess.run(base+[name,value,'--output',str(out)],env=env,capture_output=True,text=True)
 assert r.returncode==2 and not out.exists()
 assert (w/'calls.jsonl').read_bytes()==prior
(w/'result.json').write_text(json.dumps({'result':'PASS','scope':'Offline command routing, wrong-OS rejection and input validation; no real guest traffic'})+'\n')
print('PASS: nondefault SSH/namespace/domain routing, wrong OS rejected, invalid inputs make no SSH calls')
