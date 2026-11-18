#!/usr/bin/env python3.12
"""Keep two loopback-only SSH forwards for existing private lab image delivery."""
from pathlib import Path
import argparse,json,os,subprocess,time,urllib.request
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);p.add_argument('--control-plane',type=Path,required=True);p.add_argument('--worker',type=Path,required=True);p.add_argument('--worker-port',type=int,required=True);p.add_argument('--local-port',type=int,required=True);a=p.parse_args();w=a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (w,a.control_plane,a.worker)) or not all(1024<=x<=65535 for x in (a.worker_port,a.local_port)):p.error('new lab work, existing /usr/obj inputs and unprivileged ports required')
os.umask(0o077);w.mkdir();(w/'runner.py').write_bytes(Path(__file__).read_bytes());key=a.control_plane/'id_ed25519'
base=['ssh','-NT','-i',str(key),'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=120','-o','ServerAliveInterval=30','-o','ServerAliveCountMax=6']
commands=[base+['-o','UserKnownHostsFile='+str(a.control_plane/'known_hosts'),'-p','22240','-L',f'127.0.0.1:{a.local_port}:127.0.0.1:5000','tester@127.0.0.1'],base+['-o','UserKnownHostsFile='+str(a.worker/'known_hosts'),'-p',str(a.worker_port),'-R',f'127.0.0.1:5000:127.0.0.1:{a.local_port}','root@127.0.0.1']]
r={'result':'STARTING','scope':'Loopback-only access to existing disposable registry; no image publication, cluster routing or pod connectivity proof','commands':commands};children=[];logs=[]
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
try:
 for index,cmd in enumerate(commands):
  log=(w/f'tunnel-{index}.log').open('wb');logs.append(log);children.append(subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT))
 r['pids']=[x.pid for x in children];save();deadline=time.monotonic()+600
 while True:
  if any(x.poll() is not None for x in children):raise RuntimeError('a tunnel exited; inspect logs before retry')
  try:
   with urllib.request.urlopen(f'http://127.0.0.1:{a.local_port}/v2/',timeout=5) as response:
    if response.status==200:break
  except OSError:pass
  if time.monotonic()>deadline:raise RuntimeError('registry health not observed within initial observation budget')
  time.sleep(2)
 r['result']='HOST_REGISTRY_FORWARD_READY_WORKER_UNCHECKED';save();print(json.dumps(r),flush=True)
 while all(x.poll() is None for x in children):time.sleep(5)
 raise RuntimeError('a tunnel exited; peer will be closed')
except Exception as error:r.update(result='STOPPED',error=str(error))
finally:
 for child in children:
  if child.poll() is None:child.terminate()
 for child in children:
  try:child.wait(timeout=10)
  except subprocess.TimeoutExpired:child.kill();child.wait()
 for log in logs:log.close()
 save()
