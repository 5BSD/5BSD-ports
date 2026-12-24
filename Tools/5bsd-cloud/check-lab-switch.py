#!/usr/bin/env python3.12
"""Prove private VDE broadcast and learned-unicast forwarding with three ports."""
import argparse
import json
import os
from pathlib import Path
import select
import shutil
import stat
import subprocess
import time

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--switch',type=Path,required=True)
p.add_argument('--work',type=Path,required=True)
a=p.parse_args();w=a.work.resolve();switch=a.switch.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w,switch)):
    p.error('existing private switch and new work under /usr/obj required')
if switch.stat().st_uid!=os.getuid() or stat.S_IMODE(switch.stat().st_mode)!=0o700:
    p.error('switch directory must be owned by this user and mode 0700')
if not stat.S_ISSOCK((switch/'ctl').stat().st_mode):p.error('missing switch control socket')
exe=shutil.which('vde_plug')
if not exe:p.error('vde_plug required')
os.umask(0o077);w.mkdir(mode=0o700)
procs=[];files=[];r={'result':'RUNNING','scope':'Three synthetic Ethernet endpoints; not QEMU guest networking, CNI or NetworkPolicy qualification'}
macs=[bytes.fromhex('52540099000'+str(i)) for i in (1,2,3)]
def frame(dst,src,marker):return dst+src+b'\x88\xb5'+marker.ljust(46,b'\0')
def send(index,packet):
    procs[index].stdin.write(len(packet).to_bytes(2,'big')+packet);procs[index].stdin.flush()
def exact(index,count):
    data=b'';deadline=time.monotonic()+15
    while len(data)<count:
        left=deadline-time.monotonic()
        if left<=0 or not select.select([procs[index].stdout],[],[],left)[0]:raise TimeoutError('frame receive deadline')
        chunk=os.read(procs[index].stdout.fileno(),count-len(data))
        if not chunk:raise RuntimeError('endpoint closed')
        data+=chunk
    return data
def receive(index):return exact(index,int.from_bytes(exact(index,2),'big'))
try:
    for i in range(3):
        f=(w/('endpoint-%d.stderr'%i)).open('w');files.append(f)
        procs.append(subprocess.Popen([exe,'-m','0600',str(switch)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=f,bufsize=0))
    time.sleep(1)
    if any(x.poll() is not None for x in procs):raise RuntimeError('endpoint failed to connect')
    a1=frame(b'\xff'*6,macs[0],b'5bsd-broadcast-a');send(0,a1)
    if receive(1)!=a1 or receive(2)!=a1:raise AssertionError('broadcast delivery mismatch')
    b1=frame(b'\xff'*6,macs[1],b'5bsd-broadcast-b');send(1,b1)
    if receive(0)!=b1 or receive(2)!=b1:raise AssertionError('return broadcast mismatch')
    u=frame(macs[1],macs[0],b'5bsd-learned-unicast');send(0,u)
    if receive(1)!=u:raise AssertionError('unicast delivery mismatch')
    if select.select([procs[2].stdout],[],[],1)[0]:raise AssertionError('known unicast flooded to unrelated port')
    r.update(result='PASS',broadcast_recipients=2,learned_unicast_correct=True,unrelated_port_received_unicast=False)
except Exception as e:r.update(result='FAIL',error=type(e).__name__+': '+str(e))
finally:
    for proc in procs:
        if proc.poll() is None:proc.terminate()
    for proc in procs:
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()
    for f in files:f.close()
    r['owned_endpoints_reaped']=all(x.poll() is not None for x in procs)
    (w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps(r,indent=2))
raise SystemExit(r['result']!='PASS')
