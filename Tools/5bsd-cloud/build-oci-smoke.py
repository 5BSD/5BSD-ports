#!/usr/bin/env python3.12
from pathlib import Path
import shutil,subprocess,json,os,re,hashlib
def copy_file(src, dst):
 shutil.copyfile(src, dst)
 os.chmod(dst, Path(src).stat().st_mode & 0o777)

import argparse
ap=argparse.ArgumentParser(description='Build a disposable OCI smoke image; not system publication')
ap.add_argument('--work',type=Path,required=True)
ap.add_argument('--source-root',type=Path,required=True)
ap.add_argument('--runtime-binary',type=Path,default=Path('/usr/local/bin/ocijail'))
a=ap.parse_args()
base=a.work.resolve()
if not base.is_relative_to('/usr/obj') or base.exists():
 ap.error('--work must be a new directory under /usr/obj')
base.mkdir(exist_ok=True)
r=base/'root'; r.mkdir(exist_ok=True)
source=a.source_root.resolve()
tools=Path(__file__).resolve().parent
for d in ['boot/kernel','boot/defaults','rescue','dev','tests','tmp','var/run','etc','sbin','usr/local/bin','libexec']:
 (r/d).mkdir(parents=True,exist_ok=True)
shutil.copytree(source/'boot',r/'boot',dirs_exist_ok=True,
 ignore=shutil.ignore_patterns('kernel','modules','dtb','firmware',
 'loader.conf','loader.conf.local','loader.conf.d','zfs'),copy_function=copy_file)
copy_file(source/'boot/defaults/loader.conf',r/'boot/defaults/loader.conf')
for name in ['kernel','linux64.ko','linux_common.ko']:
 copy_file(source/'boot/kernel'/name,r/'boot/kernel'/name)
copy_file(source/'rescue/rescue',r/'rescue/rescue')
for name in ['sh','mount','kldload','sleep','mkdir','sysctl','ls','cat']:
 os.link(r/'rescue/rescue',r/'rescue'/name)
(r/'etc/fstab').write_text('/dev/vtbd0p2 / ufs rw 1 1\n')
(r/'bin').mkdir(); os.symlink('/rescue/sh',r/'bin/sh')
# Stage the selected ocijail binary and its actual shared-library closure.
for binary in [a.runtime_binary.resolve()]:
 copy_file(binary,r/'usr/local/bin/ocijail')
 listing=subprocess.check_output(['ldd',str(binary)],text=True)
 for path in re.findall(r'=> (/\S+)',listing):
  dst=r/path.lstrip('/'); dst.parent.mkdir(parents=True,exist_ok=True); copy_file(path,dst)
copy_file('/libexec/ld-elf.so.1',r/'libexec/ld-elf.so.1')
s=subprocess.check_output(['cc','-static','-O2','-Wall','-Wextra','-Werror',str(tools/'guest-init.c'),'-o',str(r/'sbin/oci-test-init')],stderr=subprocess.STDOUT)
script=(tools/'guest-oci-smoke.sh').read_text()
(r/'tests/guest-oci-smoke.sh').write_text(script)
(r/'tests/5bsd-cloud-disposable').write_text('OCI runtime smoke only; no capability-plane or Kubernetes acceptance.\n')
for kind in ['native','linux']:
 p=r/'tests'/kind; (p/'root/bin').mkdir(parents=True)
 config={'ociVersion':'1.0.2','root':{'path':'root'},'process':{'args':['/bin/probe'],'env':['PATH=/bin'],'cwd':'/','user':{'uid':0,'gid':0}}}
 if kind=='native':
  copy_file(source/'rescue/rescue',p/'root/bin/probe')
  config['process']['args']=['/bin/probe','-c','echo native-container-ok']
  # crunch binary dispatches by argv[0], so use sh basename.
  (p/'root/bin/probe').rename(p/'root/bin/sh');config['process']['args'][0]='/bin/sh'
 else:
  asm=base/'linux-probe.S';asm.write_text('''.global _start
.text
_start:
 mov $1,%rax
 mov $1,%rdi
 lea message(%rip),%rsi
 mov $19,%rdx
 syscall
 mov $60,%rax
 xor %rdi,%rdi
 syscall
.section .rodata
message: .ascii "linux-container-ok\\n"
''')
  subprocess.run(['cc','--target=x86_64-linux-gnu','-nostdlib','-static','-fuse-ld=lld','-Wl,--build-id=none',str(asm),'-o',str(p/'root/bin/probe')],check=True)
  subprocess.run(['brandelf','-t','Linux',str(p/'root/bin/probe')],check=True)
 (p/'config.json').write_text(json.dumps(config))
# A parent rooted at / exists only inside this disposable guest. Keep it
# created while the child exercises parent jail parameter reads/updates.
p=r/'tests/parent'; p.mkdir()
config={'ociVersion':'1.0.2','root':{'path':'/'},'process':{'args':['/bin/sh','-c','exit 0'],'env':['PATH=/rescue'],'cwd':'/','user':{'uid':0,'gid':0}}}
(p/'config.json').write_text(json.dumps(config))
p=r/'tests/child'; shutil.copytree(r/'tests/native',p,copy_function=copy_file)
config=json.loads((p/'config.json').read_text())
config['annotations']={'org.freebsd.parentJail':'cloud-parent'}
(p/'config.json').write_text(json.dumps(config))
# Exercise nested mount deletion and rollback after a later mount fails.
for kind in ['nested', 'rollback']:
 p=r/'tests'/kind
 shutil.copytree(r/'tests/native/root',p/'root',copy_function=copy_file)
 config=json.loads((r/'tests/native/config.json').read_text())
 config['mounts']=[{'destination':'/dev','type':'devfs','source':'devfs','options':[]},
                   {'destination':'/dev/fd','type':'fdescfs','source':'fdescfs','options':[]}]
 if kind=='rollback':
  config['mounts'].append({'destination':'/fail','type':'nullfs','source':'/nonexistent-oci-rollback-source','options':[]})
 (p/'config.json').write_text(json.dumps(config))
(r/'boot/loader.conf').write_text('''autoboot_delay="0"
capability_plane="NO"
required_modules="NO"
linux_common_load="YES"
linux64_load="YES"
console="comconsole"
comconsole_speed="115200"
boot_serial="YES"
boot_verbose="YES"
hw.uart.console="io:0x3f8,br:115200"
vfs.root.mountfrom="ufs:/dev/vtbd0p2"
init_path="/sbin/oci-test-init"
kern.mac_capability_isolation.enforce="0"
''')
# Override ownership in the private image only; no host chown or mount.
lines=['. type=dir uid=0 gid=0 mode=0755']
for p in sorted(r.rglob('*')):
 if p.is_symlink(): continue
 lines.append('./'+str(p.relative_to(r))+(' type=dir' if p.is_dir() else ' type=file')+' uid=0 gid=0')
(base/'ownership.mtree').write_text('\n'.join(lines)+'\n')
manifest={'scope':'OCI smoke; plane off; no Kubernetes conformance','source_root':str(source),'runtime_binary':str(a.runtime_binary.resolve()),'files':{str(p.relative_to(r)):hashlib.file_digest(p.open('rb'),'sha256').hexdigest() for p in r.rglob('*') if p.is_file() and not p.is_symlink()}}
(base/'inputs.json').write_text(json.dumps(manifest,indent=2)+'\n')
subprocess.run(['makefs','-t','ffs','-o','version=2','-s','768m','-F',str(base/'ownership.mtree'),str(base/'root.ufs'),str(r)],check=True)
subprocess.run(['mkimg','-s','gpt','-b',str(r/'boot/pmbr'),'-p','freebsd-boot:='+str(r/'boot/gptboot'),'-p','freebsd-ufs:='+str(base/'root.ufs'),'-o',str(base/'guest.img')],check=True)
