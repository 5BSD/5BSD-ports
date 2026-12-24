#!/usr/bin/env python3.12
"""Read-only live lab activity samples; QEMU running is not guest/API readiness."""
import argparse, datetime, json, os, re, socket, subprocess, time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--vm',action='append',required=True,help='name:pid:monitor-socket')
p.add_argument('--block-stats',action='store_true',help='also observe QEMU disk I/O counters; these do not establish guest health')
p.add_argument('--samples',type=int,default=6)
p.add_argument('--interval',type=float,default=10)
a=p.parse_args()
if a.work.exists() or not a.work.resolve().is_relative_to('/usr/obj') or not 1<=a.samples<=360 or not 1<=a.interval<=30:p.error('new /usr/obj work, 1..360 samples, 1..30 second interval required')
vms=[]
for value in a.vm:
 name,pid,path=value.split(':',2)
 if not re.fullmatch('[a-z0-9-]+',name) or not pid.isdigit() or not Path(path).resolve().is_relative_to('/usr/obj'):p.error('invalid VM')
 vms.append((name,int(pid),path))
os.umask(0o077);a.work.mkdir()
def command(args):
 z=subprocess.run(args,capture_output=True,text=True,timeout=5)
 if z.returncode:raise RuntimeError(z.stderr.strip())
 return z.stdout.strip()
def cpu_seconds(value):
 parts=value.split(':');return sum(float(v)*60**i for i,v in enumerate(reversed(parts)))
def monitor_command(path, command):
 with socket.socket(socket.AF_UNIX) as s:
  s.settimeout(2);s.connect(path)
  data=b''
  while b'(qemu)' not in data:
   chunk=s.recv(65536)
   if not chunk:raise RuntimeError('monitor closed before prompt')
   data+=chunk
  s.sendall((command+'\n').encode());data=b''
  while b'(qemu)' not in data:
   chunk=s.recv(65536)
   if not chunk:raise RuntimeError('monitor closed')
   data+=chunk
  # HMP echoes its command with terminal editing escapes before the first newline.
  return data.split(b'\n',1)[-1].decode(errors='replace').replace('\r','').removesuffix('(qemu) ')
def monitor(path):
 match=re.search(r'VM status: ([a-zA-Z ]+)',monitor_command(path,'info status'))
 if not match:raise RuntimeError('missing VM status')
 return match.group(1).strip()
def block_stats(path):
 raw=monitor_command(path,'info blockstats');devices={};device=None
 for line in raw.splitlines():
  match=re.fullmatch(r'(\S+): idle_time_ns=(\d+)',line.strip())
  if match:
   device=match.group(1);devices[device]={'idle_time_ns':int(match.group(2))};continue
  match=re.fullmatch(r'(Read|Write):\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)',line.strip())
  if match and device:
   kind=match.group(1).lower()
   devices[device].update({kind+'_'+key:int(value) for key,value in zip(('bytes','operations','total_time_ns','merged'),match.groups()[1:])})
  match=re.fullmatch(r'Flush:\s+(\d+)\s+(\d+)',line.strip())
  if match and device:devices[device].update(flush_operations=int(match.group(1)),flush_total_time_ns=int(match.group(2)))
 if not devices or any('read_operations' not in row or 'write_operations' not in row for row in devices.values()):
  raise RuntimeError('unrecognized HMP block statistics: '+raw)
 return devices
previous_blocks={}
previous={};last_ticks=None
for index in range(a.samples):
 now=time.monotonic();r={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'sample':index,'load_average':os.getloadavg(),'physical_power_watts':None,'guest_readiness':'NOT_MEASURED','vms':{}}
 try:
  ticks=list(map(int,command(['sysctl','-n','kern.cp_time']).split()))
  if last_ticks:
   delta=[x-y for x,y in zip(ticks,last_ticks)];r['host_cpu_busy_percent']=round(100*(1-delta[-1]/sum(delta)),2) if sum(delta)>0 else None
  last_ticks=ticks
 except Exception as e:r['host_cpu_error']=str(e)
 for key,oid in [('cpu0_temperature','dev.cpu.0.temperature'),('cpu0_frequency_mhz','dev.cpu.0.freq')]:
  try:r[key]=command(['sysctl','-n',oid])
  except Exception as e:r[key]={'unavailable':str(e)}
 for name,pid,path in vms:
  v={'pid':pid};r['vms'][name]=v
  try:
   args=command(['ps','-p',str(pid),'-o','command='])
   if 'qemu-system-x86_64' not in args or path not in args:raise RuntimeError('VM process identity mismatch')
   total=cpu_seconds(command(['ps','-p',str(pid),'-o','time=']))
   v['cpu_seconds']=total;v['qemu_run_state']=monitor(path)
   if name in previous:
    old_time,old_cpu=previous[name];delta=total-old_cpu
    v['cpu_seconds_advanced']=round(delta,3);v['cpu_cores_used']=round(delta/(now-old_time),3)
   previous[name]=(now,total)
   if a.block_stats:
    try:
     blocks=block_stats(path);v['block_io']=blocks
     if name in previous_blocks:
      deltas={}
      for device,counters in blocks.items():
       old=previous_blocks[name].get(device,{})
       deltas[device]={key:counters[key]-old[key] for key in counters if key!='idle_time_ns' and key in old}
      v['block_io_advanced']=deltas
     previous_blocks[name]=blocks
    except Exception as e:v['block_io_error']=str(e)
  except Exception as e:v['observation_error']=str(e)
 with (a.work/'samples.jsonl').open('a') as f:f.write(json.dumps(r)+'\n')
 tmp=a.work/'live.tmp';tmp.write_text(json.dumps(r,indent=2)+'\n');tmp.replace(a.work/'live.json')
 print(json.dumps(r),flush=True)
 if index+1<a.samples:time.sleep(a.interval)
(a.work/'result.json').write_text(json.dumps({'result':'OBSERVED','samples':a.samples,'scope':'host sensors and owned VM process/monitor activity only; physical power and guest/API health not measured'},indent=2)+'\n')
