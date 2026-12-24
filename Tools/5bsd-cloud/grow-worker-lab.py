#!/usr/bin/env python3.12
"""Grow an owned raw-disk worker fixture online; never shrink or reboot it."""
import argparse,json,socket,subprocess,re,shlex,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ('work','worker','control-plane'):p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--ssh-port',type=int,default=22241,help='disposable worker SSH port')
p.add_argument('--pid',type=int,required=True);p.add_argument('--size-gib',type=int,required=True)
p.add_argument('--resume-existing-capacity',action='store_true',help='finish partition/filesystem growth when backing size already exactly matches the target')
a=p.parse_args()
if not 1024<=a.ssh_port<=65535:p.error('SSH port must be unprivileged')
w=a.work.resolve();worker=a.worker.resolve();cp=a.control_plane.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w,worker,cp)) or not 8<=a.size_gib<=64:p.error('new lab work, existing /usr/obj guests and target 8..64 GiB required')
image=worker/'guest.img';monitor=worker/'monitor.sock';size=a.size_gib*1024**3
assert image.is_file() and not image.is_symlink() and (image.stat().st_size<size or (a.resume_existing_capacity and image.stat().st_size==size)),'growth only on regular raw fixture'
command=subprocess.check_output(['ps','-p',str(a.pid),'-o','command='],text=True)
assert 'qemu-system-x86_64' in command and 'file='+str(image)+',format=raw' in command and str(monitor) in command,'VM identity mismatch'
w.mkdir(mode=0o700);r={'result':'RUNNING','scope':'online disposable guest disk growth; no host disk changes or reboot','old_bytes':image.stat().st_size,'new_bytes':size,'steps':[]}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
s=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=30','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(worker/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',str(a.ssh_port),'root@127.0.0.1']
def remote(name,script,timeout=90):
 z=subprocess.run(s+['sh -s'],input=script,text=True,capture_output=True,timeout=timeout)
 (w/(name+'.stdout')).write_text(z.stdout);(w/(name+'.stderr')).write_text(z.stderr);r['steps'].append({'name':name,'exit':z.returncode});save();assert z.returncode==0,name+' failed; inspect before any further action'
 return z.stdout
def hmp(cmd):
 with socket.socket(socket.AF_UNIX) as sock:
  sock.settimeout(10);sock.connect(str(monitor));data=b''
  while b'(qemu)' not in data:
   chunk=sock.recv(65536)
   if not chunk:raise RuntimeError('QEMU monitor closed')
   data+=chunk
  sock.sendall((cmd+'\n').encode());data=b''
  while b'(qemu)' not in data:
   chunk=sock.recv(65536)
   if not chunk:raise RuntimeError('QEMU monitor closed')
   data+=chunk
  return data.decode(errors='replace')
save()
try:
 backup=remote('partition-before','set -eu\ntest -f /tests/5bsd-cloud-disposable\nif service kubelet onestatus >/dev/null 2>&1; then exit 1; fi\nif service crio onestatus >/dev/null 2>&1; then exit 1; fi\ntest -x /etc/rc.d/growfs_postboot\nif service growfs_postboot enabled >/dev/null 2>&1; then echo "automatic growfs_postboot must be disabled before explicit growth" >&2; exit 64; fi\nlockf -t 0 /var/run/growfs_postboot.lock true\nif pgrep -x growfs >/dev/null; then echo "growfs already active" >&2; exit 64; fi\ngpart backup vtbd0\n')
 entries=[line.split() for line in backup.splitlines() if line.split() and line.split()[0].isdigit()]
 assert len(entries)==2 and entries[0][:2]==['1','freebsd-boot'] and entries[1][:2]==['2','freebsd-ufs'],'unexpected partition layout'
 mounts=remote('mount-before','mount -p\n')
 assert any(line.split()[:3]==['/dev/vtbd0p2','/','ufs'] for line in mounts.splitlines()),'unexpected root filesystem'
 info=hmp('info block');(w/'block-before.txt').write_text(info)
 assert re.search(r'virtio0.*'+re.escape(str(image)),info),'unexpected QEMU disk mapping'
 if image.stat().st_size<size:
  result=hmp('block_resize virtio0 '+str(a.size_gib)+'G');(w/'block-resize.txt').write_text(result)
 else:r['resumed_existing_capacity']=True
 assert image.stat().st_size==size,'raw image did not reach requested size'
 remote('grow','''set -eu
test -f /tests/5bsd-cloud-disposable
bytes=$(diskinfo /dev/vtbd0 | awk '{print $3}')
test "$bytes" -eq SIZE
gpart recover vtbd0
gpart resize -i 2 vtbd0
growfs -y /
gpart backup vtbd0
df -Pk /
'''.replace('SIZE',str(size)),180)
 r['result']='GROWN; service and workload recovery still required'
except Exception as e:
 r.update(result='FAIL',error=str(e))
 if isinstance(e,subprocess.TimeoutExpired):r['failure_kind']='OBSERVATION_TIMEOUT; inspect current geometry and growfs process before retry'
finally:save()
print(json.dumps(r,indent=2));raise SystemExit(r['result'].startswith('FAIL'))
