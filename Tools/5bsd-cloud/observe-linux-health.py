#!/usr/bin/env python3.12
"""Timestamp SSH connection/authentication/guest/API stages; read-only lab probe."""
import argparse, datetime, json, os, selectors, signal, subprocess, time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--timeout',type=int,default=150)
p.add_argument('--ssh-port',type=int,default=22240)
a=p.parse_args();cp=a.control_plane.resolve();w=a.work.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in [w,cp]) or not 30<=a.timeout<=300:p.error('new work and control-plane under /usr/obj; timeout 30..300 seconds')
if not 1<=a.ssh_port<=65535:p.error('SSH port must be 1..65535')
os.umask(0o077);w.mkdir()
script="""set -u
test -f /etc/5bsd-cloud-disposable || exit 64
printf 'GUEST_EXECUTION_STARTED\\n'
date -u
cat /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
printf 'API_PROBE_STARTED\\n'
sudo timeout -k 5 60 kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=30s get --raw=/readyz
code=$?
printf '\\nAPI_EXIT=%s\\n' "$code"
exit "$code"
"""
cmd=['ssh','-v','-o','BatchMode=yes','-o','ConnectTimeout=45','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',str(a.ssh_port),'tester@127.0.0.1','timeout -k 5 100 sh -s']
r={'result':'RUNNING','api_health':'NOT_OBSERVED','ssh_port':a.ssh_port,'control_plane':str(cp),'scope':'one bounded read-only SSH/API observation; not VM power state, node Ready or workload acceptance','started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'deadline_seconds':a.timeout,'events':[]}
def save():
 tmp=w/'live.tmp';tmp.write_text(json.dumps(r,indent=2)+'\n');tmp.replace(w/'result.json')
save();start=time.monotonic();proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
proc.stdin.write(script.encode());proc.stdin.close()
sel=selectors.DefaultSelector();buffers={};logs={}
for name,stream in [('stdout',proc.stdout),('stderr',proc.stderr)]:
 os.set_blocking(stream.fileno(),False);sel.register(stream,selectors.EVENT_READ,name);buffers[name]=b'';logs[name]=(w/(name+'.log')).open('wb')
def line(name,text):
 event=None
 if name=='stderr':
  for needle,label in [('Connection established.','tcp_connected'),('Remote protocol version','ssh_banner_received'),('Authenticated to ','ssh_authenticated')]:
   if needle in text:event=label
 else:
  if text=='GUEST_EXECUTION_STARTED':event='guest_execution_started'
  elif text=='API_PROBE_STARTED':event='api_probe_started'
  elif text.startswith('API_EXIT='):
   r['api_exit_code']=int(text.split('=',1)[1]);r['api_health']='PASS' if r['api_exit_code']==0 else 'FAIL';event='api_probe_finished'
 if event:
  r['events'].append({'event':event,'elapsed_seconds':round(time.monotonic()-start,3)});save()
expired=False
while sel.get_map():
 if not expired and time.monotonic()-start>a.timeout:
  expired=True
  try:os.killpg(proc.pid,signal.SIGKILL)
  except ProcessLookupError:pass
 for key,_ in sel.select(timeout=0.25):
  chunk=os.read(key.fileobj.fileno(),65536);name=key.data
  if not chunk:
   if buffers[name]:line(name,buffers[name].decode(errors='replace'))
   sel.unregister(key.fileobj);key.fileobj.close();continue
  logs[name].write(chunk);logs[name].flush();buffers[name]+=chunk
  while b'\n' in buffers[name]:
   value,buffers[name]=buffers[name].split(b'\n',1);line(name,value.decode(errors='replace').rstrip('\r'))
code=proc.wait()
for log in logs.values():log.close()
r.update(result='TIMEOUT' if expired else ('PASS' if code==0 and r['api_health']=='PASS' else 'FAIL'),ssh_exit_code=code,elapsed_seconds=round(time.monotonic()-start,3))
save();print(json.dumps(r,indent=2))
raise SystemExit(r['result']!='PASS')
