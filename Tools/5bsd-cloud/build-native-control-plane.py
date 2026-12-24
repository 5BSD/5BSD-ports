#!/usr/bin/env python3.12
"""Create a dedicated disposable native control-plane guest from a verified lab root."""
import argparse,hashlib,json,os,shutil,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--source-fixture',type=Path,required=True)
a=p.parse_args();w=a.work.resolve();src=a.source_fixture.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in [w,src]):p.error('new work and source under /usr/obj required')
os.umask(0o077);w.mkdir()
r={'result':'RUNNING','scope':'dedicated two-vCPU application test VM; inherited mixed staged base/host libraries, capability plane off; not matching-base or production acceptance'}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
def sha(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(cmd):
 with (w/'build.log').open('a') as log:subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
save()
try:
 parent=json.loads((src/'inputs.json').read_text())
 assert (src/'root/tests/5bsd-cloud-disposable').is_file()
 for name,digest in parent['files'].items():
  f=src/'root'/name
  assert f.resolve().is_relative_to(src/'root') and not f.is_symlink()
  assert sha(f)==digest,'source fixture changed: '+name
 r['parent_manifest_sha256']=sha(src/'inputs.json');r['parent_scope']=parent['scope']
 root=w/'root';shutil.copytree(src/'root',root,symlinks=True)
 tools=w/'test-tools'
 run(['python3.12',str(Path(__file__).with_name('prepare-native-test-tools.py')),'--base-root',str(root),'--work',str(tools)])
 shutil.copytree(tools/'root',root,symlinks=True,dirs_exist_ok=True)
 r['test_tool_manifest_sha256']=sha(tools/'result.json')
 service_tools=w/'service-tools'
 run(['python3.12',str(Path(__file__).with_name('prepare-native-test-tools.py')),'--service-tools','--base-root',str(root),'--work',str(service_tools)])
 shutil.copytree(service_tools/'root',root,symlinks=True,dirs_exist_ok=True)
 r['service_tool_manifest_sha256']=sha(service_tools/'result.json')
 (root/'etc/rc.conf').write_text('crio_enable="NO"\nkubelet_enable="NO"\n')
 with (root/'boot/loader.conf').open('a') as f:f.write('virtio_random_load="YES"\n')
 script=Path(__file__).with_name('guest-native-control-plane.sh')
 shutil.copy2(script,root/'tests/guest-oci-smoke.sh');run(['sh','-n',str(script)])
 for key in (root/'etc/ssh').glob('ssh_host_*'):key.unlink()
 run(['ssh-keygen','-t','ed25519','-N','','-f',str(root/'etc/ssh/ssh_host_ed25519_key')])
 public=(root/'etc/ssh/ssh_host_ed25519_key.pub').read_text().split()
 (w/'known_hosts').write_text('[127.0.0.1]:22242 '+public[0]+' '+public[1]+'\n')
 entries=['. type=dir uid=0 gid=0 mode=0755'];hashes={}
 for f in sorted(root.rglob('*')):
  name='./'+str(f.relative_to(root));assert not any(c.isspace() for c in name)
  if f.is_symlink():entries.append(name+' type=link uid=0 gid=0 link='+os.readlink(f))
  else:
   entries.append(name+(' type=dir' if f.is_dir() else ' type=file')+' uid=0 gid=0 mode='+format(f.stat().st_mode&0o7777,'04o'))
   if f.is_file():hashes[str(f.relative_to(root))]=sha(f)
 (w/'ownership.mtree').write_text('\n'.join(entries)+'\n')
 (w/'inputs.json').write_text(json.dumps({'scope':r['scope'],'parent_manifest_sha256':r['parent_manifest_sha256'],'files':hashes},indent=2)+'\n')
 run(['makefs','-t','ffs','-o','version=2','-s','6g','-F',str(w/'ownership.mtree'),str(w/'root.ufs'),str(root)])
 run(['mkimg','-s','gpt','-b',str(root/'boot/pmbr'),'-p','freebsd-boot:='+str(root/'boot/gptboot'),'-p','freebsd-ufs:='+str(w/'root.ufs'),'-o',str(w/'guest.img')])
 cmd=['/usr/local/bin/qemu-system-x86_64','-accel','tcg','-machine','q35','-cpu','max','-m','3072','-smp','2','-object','rng-random,id=rng0,filename=/dev/urandom','-device','virtio-rng-pci,rng=rng0','-drive','file='+str(w/'guest.img')+',format=raw,if=virtio','-netdev','user,id=nat,hostfwd=tcp:127.0.0.1:22242-:22','-device','virtio-net-pci,netdev=nat,mac=52:54:00:55:02:01','-netdev','socket,id=cluster,listen=127.0.0.1:22444','-device','virtio-net-pci,netdev=cluster,mac=52:54:00:55:02:02','-display','none','-monitor','unix:'+str(w/'monitor.sock')+',server=on,wait=off','-serial','file:'+str(w/'serial.log')]
 (w/'run-command.json').write_text(json.dumps({'command':cmd,'cpus':2,'memory_mib':3072,'scope':r['scope']},indent=2)+'\n')
 r.update(result='BUILT',guest_image_sha256=sha(w/'guest.img'),boot_test='NOT_RUN',runtime_test='NOT_RUN')
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='BUILT')
