#!/usr/bin/env python3.12
"""Validate worker launch networking without booting fixture images."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--launcher',type=Path,required=True)
p.add_argument('--work',type=Path,required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new /usr/obj work required')
os.umask(0o077);w.mkdir(mode=0o700);worker=w/'worker';worker.mkdir();(worker/'guest.img').touch();(worker/'inputs.json').write_text('{}\n');switch=w/'switch';switch.mkdir(mode=0o700)
sock=socket.socket(socket.AF_UNIX);sock.bind(str(switch/'ctl'));(switch/'ctl').chmod(0o600)
rows=[]
def run(name,args,success):
 r=subprocess.run([sys.executable,str(a.launcher),'--work',str(worker),'--print-command',*args],capture_output=True,text=True,timeout=10)
 if (r.returncode==0)!=success:raise AssertionError((name,r.returncode,r.stderr))
 if set(x.name for x in worker.iterdir())!={'guest.img','inputs.json'}:raise AssertionError('print-only mode mutated fixture')
 rows.append({'case':name,'result':'PASS','exit':r.returncode})
 return json.loads(r.stdout) if success else None
try:
 old=run('legacy_default',[],True)['command']
 if 'socket,id=cluster,connect=127.0.0.1:22443' not in old or old[old.index('-smp')+1]!='2':raise AssertionError('legacy topology or vCPU count changed')
 if old[old.index('-object')+1] != 'rng-random,id=rng0,filename=/dev/urandom' or old[old.index('-device')+1] != 'virtio-rng-pci,rng=rng0':raise AssertionError('worker lacks a host-backed VirtIO entropy device')
 one=run('shared_node_3',['--switch-socket',str(switch),'--node-id','3'],True)['command']
 two=run('shared_node_4',['--switch-socket',str(switch),'--node-id','4'],True)['command']
 for command,node in [(one,'03'),(two,'04')]:
  if 'vde,id=cluster,sock='+str(switch) not in command:raise AssertionError('VDE backend missing')
  for net,last in [('nat','01'),('cluster','02')]:
   if f'virtio-net-pci,netdev={net},mac=52:54:00:55:{node}:{last}' not in command:raise AssertionError('NIC identity mismatch')
  if command[command.index('-smp')+1]!='2':raise AssertionError('vCPU count changed')
 run('missing_shared_identity',['--switch-socket',str(switch)],False)
 run('ambiguous_backend',['--switch-socket',str(switch),'--control-plane-link-port','22443','--node-id','3'],False)
 run('invalid_identity',['--node-id','255'],False)
 run('privileged_ssh_port',['--ssh-port','22'],False)
 (switch/'ctl').chmod(0o666)
 run('nonprivate_switch',['--switch-socket',str(switch),'--node-id','3'],False)
finally:
 sock.close();(switch/'ctl').unlink()
r={'result':'PASS','scope':'Actual launcher validation/command construction; no VM boot or guest networking acceptance','launcher_sha256':hashlib.sha256(a.launcher.read_bytes()).hexdigest(),'cases':rows}
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2))
