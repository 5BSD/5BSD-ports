#!/usr/bin/env python3.12
"""Build a disposable CRI/kubelet worker; no host mounts or system publication."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from cni_package import verified_cni_package
def verified_conmon(proof_path, port):
    proof_path = proof_path.resolve()
    if not proof_path.is_relative_to('/usr/obj'):
        raise ValueError('conmon build report must be under /usr/obj')
    proof = json.loads(proof_path.read_text())
    if any(proof.get(key) != 'PASS' for key in ('result', 'stage', 'check-plist', 'package')):
        raise ValueError('passing conmon stage/plist/package report required')
    patches = {x.name: hashlib.sha256(x.read_bytes()).hexdigest() for x in (port / 'files').glob('patch-*')}
    if not patches or proof.get('patch_sha256') != patches:
        raise ValueError('conmon report does not match maintained port patches')
    binary = Path(proof['stage_binary']).resolve()
    if not binary.is_relative_to('/usr/obj') or binary.name != 'conmon':
        raise ValueError('invalid conmon artifact path')
    if hashlib.sha256(binary.read_bytes()).hexdigest() != proof['stage_binary_sha256']:
        raise ValueError('conmon artifact hash mismatch')
    return binary

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--conmon-build-report', type=Path, required=True)
p.add_argument('--cni-build-report', type=Path, required=True)
p.add_argument('--oci-root', type=Path, required=True)
p.add_argument('--source-root', type=Path, required=True)
p.add_argument('--ports', type=Path, required=True)
p.add_argument('--crictl', type=Path, required=True)
p.add_argument('--authorized-key', type=Path, required=True)
a = p.parse_args()
b = a.work.resolve()
if not b.is_relative_to('/usr/obj') or b.exists():
    p.error('--work must be a new directory under /usr/obj')
try:
    conmon_binary = verified_conmon(a.conmon_build_report, a.ports / 'sysutils/conmon')
    cni_payloads, cni_evidence = verified_cni_package(a.cni_build_report, a.ports / 'net/containernetworking-plugins')
except (ValueError, KeyError, OSError) as error:
    p.error(str(error))

def copy(src, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    shutil.copyfile(src, dst)
    dst.chmod(Path(src).stat().st_mode & 0o777)
    return str(dst)
b.mkdir(mode=0o700, parents=True)
r = b / 'root'
shutil.copytree(a.oci_root, r, symlinks=True, copy_function=copy)
# Staged base configuration, never the live host's password or SSH files.
shutil.copytree(a.source_root / 'etc', r / 'etc', symlinks=True,
                dirs_exist_ok=True, copy_function=copy)
master = r / 'etc/master.passwd'
rows = master.read_text().splitlines()
rows = [line.rsplit(':',1)[0] + ':/bin/sh' if line.startswith('root:') else line for line in rows]
master.chmod(0o600)
master.write_text('\n'.join(rows) + '\n')
subprocess.run(['pwd_mkdb','-p','-d',str(r/'etc'),str(master)],check=True)
for directory in ['bin','sbin','usr/bin','usr/sbin','usr/libexec','lib','libexec']:
    shutil.copytree(a.source_root/directory,r/directory,symlinks=True,dirs_exist_ok=True,copy_function=copy)
for name in ['hostname', 'ifconfig', 'route', 'ps', 'kill', 'rm', 'chmod', 'chown', 'tar']:
    os.link(r / 'rescue/rescue', r / 'rescue' / name)
def executable(src, dest):
    copy(src, r / dest.lstrip('/'))
    out = subprocess.run(['ldd', str(src)], text=True, capture_output=True)
    for dep in re.findall(r'=> (/\S+)', out.stdout):
        copy(dep, r / dep.lstrip('/'))
for name in ['sshd']:
    executable(a.source_root / 'usr/sbin' / name, '/usr/sbin/' + name)
for src in (a.source_root / 'usr/libexec').glob('sshd*'):
    executable(src, '/usr/libexec/' + src.name)
for name in ['crio', 'kubelet', 'kubeadm', 'kube-proxy', 'ocijail']:
    port = 'cri-o' if name == 'crio' else name
    executable(a.ports / 'sysutils' / port / 'work/stage/usr/local/bin' / name,
               '/usr/local/bin/' + name)
executable(conmon_binary, '/usr/local/bin/conmon')
executable(a.crictl, '/usr/local/bin/crictl')
cni_dir = r / 'usr/local/libexec/cni'
# The supplied OCI root may contain old plugins; use only the verified package.
if cni_dir.is_symlink():
    cni_dir.unlink()
elif cni_dir.exists():
    shutil.rmtree(cni_dir)
cni_dir.mkdir(parents=True)
cni_sources = b / 'cni-package'
cni_sources.mkdir()
for name, data in cni_payloads.items():
    source = cni_sources / name
    source.write_bytes(data)
    source.chmod(0o555)
    executable(source, '/usr/local/libexec/cni/' + name)
for pattern in ['lib*.so*', 'pam*.so*']:
    for lib in (a.source_root / 'usr/lib').glob(pattern):
        if lib.is_file(): copy(lib, r / 'usr/lib' / lib.name)
for name in ['linux64.ko','linux_common.ko','linprocfs.ko','linsysfs.ko']:
    copy(a.source_root / 'boot/kernel' / name, r / 'boot/kernel' / name)
for d in ['var/tmp','tmp','usr/local/etc/crio','usr/local/etc/containers','usr/local/etc/cni/net.d','root/.ssh','var/log','var/empty','var/db/crio','var/run','usr/local/etc/kubernetes','var/lib/kubelet']:
    (r / d).mkdir(parents=True, exist_ok=True)
(r/'tmp').chmod(0o1777)
(r/'var/tmp').chmod(0o1777)
(r / 'root').chmod(0o700)
(r / 'root/.ssh').chmod(0o700)
copy(a.authorized_key, r / 'root/.ssh/authorized_keys')
(r / 'root/.ssh/authorized_keys').chmod(0o600)
# No staged private host key is used.
for key in (r / 'etc/ssh').glob('ssh_host_*'): key.unlink()
subprocess.run(['ssh-keygen','-t','ed25519','-N','','-f',str(r/'etc/ssh/ssh_host_ed25519_key')], check=True, stdout=subprocess.DEVNULL)
(r / 'etc/ssh/sshd_config').write_text('HostKey /etc/ssh/ssh_host_ed25519_key\nPermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM no\nAuthorizedKeysFile .ssh/authorized_keys\nSubsystem sftp internal-sftp\n')
(r / 'etc/resolv.conf').write_text('nameserver 10.0.2.3\n')
(r / 'etc/fstab').write_text('/dev/vtbd0p2 / ufs rw 1 1\n')
(r / 'usr/local/etc/containers/policy.json').write_text('{"default":[{"type":"insecureAcceptAnything"}]}\n')
(r / 'usr/local/etc/containers/storage.conf').write_text('[storage]\ndriver="vfs"\ngraphroot="/var/db/containers/storage"\nrunroot="/var/run/containers/storage"\n')
(r / 'usr/local/etc/containers/registries.conf').write_text('unqualified-search-registries=[]\n')
(r / 'usr/local/etc/crio/crio.conf').write_text('''[crio]
root = "/var/db/containers/storage"
runroot = "/var/run/containers/storage"
storage_driver = "vfs"
[crio.runtime]
default_runtime = "ocijail"
conmon = "/usr/local/bin/conmon"
[crio.runtime.runtimes.ocijail]
runtime_path = "/usr/local/bin/ocijail"
runtime_root = "/var/run/ocijail"
[crio.image]
pause_image = "quay.io/dougrabson/pause@sha256:cc02d4cafcd813d02fb4137d83a9fbde86830d684329be422e3ce1df2ab1d583"
[crio.network]
network_dir = "/usr/local/etc/cni/net.d"
plugin_dirs = ["/usr/local/libexec/cni"]
''')
(r / 'usr/local/etc/crictl.yaml').write_text('runtime-endpoint: unix:///var/run/crio/crio.sock\ntimeout: 60\n')
copy(a.ports/'sysutils/kubelet/work/stage/usr/local/etc/rc.d/kubelet', r/'usr/local/etc/rc.d/kubelet')
copy(a.ports/'sysutils/cri-o/work/stage/usr/local/etc/rc.d/crio', r/'usr/local/etc/rc.d/crio')
(r/'etc/rc.conf').write_text('crio_enable="YES"\nkubelet_enable="YES"\nkubelet_flags="--node-ip=172.30.55.2"\n')
copy(Path(__file__).with_name('guest-worker.sh'), r / 'tests/guest-oci-smoke.sh')
with (r / 'boot/loader.conf').open('a') as f:
    f.write('linprocfs_load="YES"\nlinsysfs_load="YES"\nkern.racct.enable="1"\n')
entries = ['. type=dir uid=0 gid=0 mode=0755']
for f in sorted(r.rglob('*')):
    name = './' + str(f.relative_to(r))
    if any(c.isspace() for c in name): p.error('unsupported whitespace in fixture pathname')
    if f.is_symlink(): entries.append(name + ' type=link uid=0 gid=0 link=' + os.readlink(f))
    else: entries.append(name + (' type=dir' if f.is_dir() else ' type=file') + ' uid=0 gid=0 mode=' + format(f.stat().st_mode & 0o7777, '04o'))
(b / 'ownership.mtree').write_text('\n'.join(entries) + '\n')
manifest = {'scope':'mixed staged base and host libraries; plane off; experimental worker',
 'cni_build_report':str(a.cni_build_report.resolve()),
 'cni_package':cni_evidence,
 'conmon_build_report':str(a.conmon_build_report.resolve()),
 'conmon_build_report_sha256':hashlib.sha256(a.conmon_build_report.read_bytes()).hexdigest(),
 'files':{str(f.relative_to(r)):hashlib.file_digest(f.open('rb'),'sha256').hexdigest() for f in r.rglob('*') if f.is_file() and not f.is_symlink()}}
(b / 'inputs.json').write_text(json.dumps(manifest,indent=2) + '\n')
subprocess.run(['makefs','-t','ffs','-o','version=2','-s','6g','-F',str(b/'ownership.mtree'),str(b/'root.ufs'),str(r)],check=True)
subprocess.run(['mkimg','-s','gpt','-b',str(r/'boot/pmbr'),'-p','freebsd-boot:='+str(r/'boot/gptboot'),'-p','freebsd-ufs:='+str(b/'root.ufs'),'-o',str(b/'guest.img')],check=True)
