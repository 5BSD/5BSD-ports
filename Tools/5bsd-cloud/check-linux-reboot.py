#!/usr/bin/env python3.12
"""Reboot only the marked disposable Linux control plane and qualify recovery."""
import argparse,datetime,json,os,shlex,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--control-plane',type=Path,required=True)
a=p.parse_args();w=a.work.resolve();cp=a.control_plane.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (w,cp)):p.error('new work and control plane under /usr/obj required')
os.umask(0o077);w.mkdir()
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=20','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p','22240','tester@127.0.0.1']
r={'result':'RUNNING','scope':'graceful reboot/recovery of existing disposable Linux control plane; no host reboot, data reset or forced VM reset','started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'attempts':[]}
def save():
 t=w/'result.tmp';t.write_text(json.dumps(r,indent=2)+'\n');t.replace(w/'result.json')
def run(script,name,timeout=90):
 start=time.monotonic()
 try:
  z=subprocess.run(ssh+['sh -s'],input=script,text=True,capture_output=True,timeout=timeout)
  code=z.returncode;out=z.stdout;err=z.stderr
 except subprocess.TimeoutExpired as e:
  code=124;out=e.stdout or b'';err=e.stderr or b''
  if isinstance(out,bytes):out=out.decode(errors='replace')
  if isinstance(err,bytes):err=err.decode(errors='replace')
 (w/(name+'.stdout')).write_text(out);(w/(name+'.stderr')).write_text(err)
 return code,out,round(time.monotonic()-start,3)
guard='set -eu\ntest -f /etc/5bsd-cloud-disposable\ntest "$(uname -s)" = Linux\ntest "$(getconf _NPROCESSORS_ONLN)" = 2\n'
save()
try:
 code,out,elapsed=run(guard+'cat /proc/sys/kernel/random/boot_id\n','before-identity')
 assert code==0,'could not verify disposable guest identity'
 old=out.strip();assert len(old)==36 and all(c in '0123456789abcdef-' for c in old),'invalid boot ID'
 r['before_boot_id']=old;save()
 code,out,elapsed=run(guard+'''date -u
cat /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
sudo timeout -k 5 20 systemctl --no-pager status containerd kubelet || :
sudo timeout -k 5 20 journalctl -u containerd -u kubelet --no-pager -n 100 || :
''','before-diagnostics',90)
 r['diagnostics_exit_code']=code;save()
 code,out,elapsed=run(guard+'test "$(cat /proc/sys/kernel/random/boot_id)" = '+shlex.quote(old)+'\nsudo systemctl reboot --no-block\n','reboot-request',60)
 r['reboot_request_exit_code']=code;save()
 # A disconnect is not proof that reboot happened. Observe identity and health.
 deadline=time.monotonic()+600
 while time.monotonic()<deadline:
  n=len(r['attempts'])+1
  code,out,elapsed=run(guard+'''printf 'BOOT_ID='
cat /proc/sys/kernel/random/boot_id
printf 'API_READY_BEGIN\\n'
sudo timeout -k 5 35 kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=30s get --raw=/readyz
printf '\\nNODES_BEGIN\\n'
sudo timeout -k 5 35 kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=30s get nodes -o json
''','recovery-%02d'%n,90)
  item={'attempt':n,'exit_code':code,'elapsed_seconds':elapsed};r['attempts'].append(item)
  if out.startswith('BOOT_ID='):
   boot=out.splitlines()[0].removeprefix('BOOT_ID=');item['boot_id']=boot
   item['boot_changed']=boot!=old
   if code==0 and boot!=old and '\nNODES_BEGIN\n' in out:
    readiness,raw=out.split('\nNODES_BEGIN\n',1)
    assert readiness.split('API_READY_BEGIN\n',1)[1].strip()=='ok','unexpected readiness response'
    nodes=json.loads(raw)['items'];item['nodes']={x['metadata']['name']:any(c['type']=='Ready' and c['status']=='True' for c in x.get('status',{}).get('conditions',[])) for x in nodes}
    # Require both OS families and every registered node Ready.
    systems={x['metadata']['labels'].get('kubernetes.io/os') for x in nodes}
    if systems>={'linux','freebsd'} and all(item['nodes'].values()):
     r.update(result='PASS',after_boot_id=boot);save();break
  save();time.sleep(10)
 else:raise RuntimeError('recovery deadline: changed boot ID plus healthy API and all Linux/FreeBSD nodes Ready not established')
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
