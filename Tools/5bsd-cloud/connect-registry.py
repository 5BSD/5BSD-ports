#!/usr/bin/env python3.12
"""Own loopback-only SSH registry tunnels for marked disposable lab guests."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
import urllib.request

class StopRequested(Exception):
    pass

def parse(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('work','cp-key','cp-known-hosts','worker-key','worker-known-hosts'):
        p.add_argument('--'+name,type=Path,required=True)
    for name in ('cp-port','worker-port','local-port'):
        p.add_argument('--'+name,type=int,required=True)
    a=p.parse_args(argv)
    for name in ('cp_port','worker_port','local_port'):
        if not 1024 <= getattr(a,name) <= 65535: p.error('ports must be unprivileged')
    for name in ('cp_key','cp_known_hosts','worker_key','worker_known_hosts'):
        raw=getattr(a,name); path=raw.resolve()
        if raw.is_symlink() or not path.is_relative_to('/usr/obj') or not path.is_file(): p.error(name+' must be an existing regular lab file under /usr/obj')
        setattr(a,name,path)
    a.work=a.work.resolve()
    if not a.work.is_relative_to('/usr/obj') or a.work.exists(): p.error('new /usr/obj evidence directory required')
    return a

def ssh_base(key,known,port):
    return ['ssh','-F','/dev/null','-i',str(key),'-p',str(port),'-o','IdentitiesOnly=yes','-o','BatchMode=yes',
      '-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),
      '-o','GlobalKnownHostsFile=/dev/null','-o','ConnectTimeout=30']

def commands(a):
    opts=['-NT','-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=30','-o','ServerAliveCountMax=6']
    cp=ssh_base(a.cp_key,a.cp_known_hosts,a.cp_port)
    worker=ssh_base(a.worker_key,a.worker_known_hosts,a.worker_port)
    return [cp+opts+['-L',f'127.0.0.1:{a.local_port}:127.0.0.1:5000','tester@127.0.0.1'],
            worker+opts+['-R',f'127.0.0.1:5000:127.0.0.1:{a.local_port}','root@127.0.0.1']],worker

def check_keys(a):
    for known,port in ((a.cp_known_hosts,a.cp_port),(a.worker_known_hosts,a.worker_port)):
        subprocess.run(['ssh-keygen','-F',f'[127.0.0.1]:{port}','-f',str(known)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def stop_children(children, timeout=10):
    for child in children:
        if child.poll() is None:
            try: child.terminate()
            except ProcessLookupError: pass
    for child in children:
        try: child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try: child.kill()
            except ProcessLookupError: pass
            child.wait()

def run(a):
    os.umask(0o077); a.work.mkdir(mode=0o700)
    shutil.copyfile(__file__,a.work/'runner.py')
    tunnel,worker=commands(a); result={'result':'STARTING','scope':'Authenticated SSH loopback registry transport only; no publication, image authentication, pod traffic or disk-pressure qualification','commands':tunnel}
    def save(): (a.work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    children=[];logs=[]; old_handlers={}
    def on_signal(signum,frame): raise StopRequested('signal '+str(signum))
    try:
        for sig in (signal.SIGINT,signal.SIGTERM): old_handlers[sig]=signal.signal(sig,on_signal)
        save()
        check_keys(a)
        # Check both disposable identities before opening any listener.
        subprocess.run(ssh_base(a.cp_key,a.cp_known_hosts,a.cp_port)+['tester@127.0.0.1','test -f /etc/5bsd-cloud-disposable'],check=True,timeout=60,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        subprocess.run(worker+['root@127.0.0.1','test -f /tests/5bsd-cloud-disposable'],check=True,timeout=60,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for i,cmd in enumerate(tunnel):
            log=(a.work/f'tunnel-{i}.log').open('wb');logs.append(log)
            children.append(subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT))
        result['pids']=[child.pid for child in children];save()
        deadline=time.monotonic()+120
        while True:
            if any(child.poll() is not None for child in children): raise RuntimeError('tunnel exited; inspect logs')
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{a.local_port}/v2/',timeout=5) as response:
                    if response.status==200: break
            except OSError: pass
            if time.monotonic()>=deadline: raise RuntimeError('host registry readiness not observed')
            time.sleep(2)
        subprocess.run(worker+['root@127.0.0.1','test -f /tests/5bsd-cloud-disposable && fetch -qo /dev/null http://127.0.0.1:5000/v2/'],check=True,timeout=60,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if any(child.poll() is not None for child in children): raise RuntimeError('tunnel exited during probe')
        result['result']='READY';save();print(json.dumps(result),flush=True)
        while all(child.poll() is None for child in children): time.sleep(2)
        raise RuntimeError('tunnel exited after readiness')
    except StopRequested as e: result.update(result='STOPPED',reason=str(e))
    except Exception as e: result.update(result='FAILED',error=str(e))
    finally:
        for sig in old_handlers: signal.signal(sig,signal.SIG_IGN)
        stop_children(children)
        for log in logs: log.close()
        result['children_reaped']=all(child.poll() is not None for child in children)
        save()
        for sig,handler in old_handlers.items(): signal.signal(sig,handler)
    return 0 if result['result']=='STOPPED' and result['children_reaped'] else 1

if __name__=='__main__': raise SystemExit(run(parse()))
