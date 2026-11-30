#!/usr/bin/env python3.12
"""Build a disposable CRI/kubelet worker; no host mounts or system publication."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from worker_kernel import copy_staged_kernel_tree
from worker_packages import verified_worker_packages
from worker_base_repository import (verify_base_repository,
                                    install_base_then_worker_packages)
from worker_provenance import verify_staged_source
from worker_base import copy_staged_base
from worker_boot_config import prejoin_rc_conf

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--package-set-result', type=Path, required=True)
p.add_argument('--pkg-static', type=Path, default=Path('/usr/local/sbin/pkg-static'))
p.add_argument('--oci-root', type=Path, required=True)
p.add_argument('--source-root', type=Path, required=True)
p.add_argument('--source-provenance', type=Path, required=True,
               help='build-bsd source-provenance.json for --source-root')
p.add_argument('--base-repository-provenance', type=Path, required=True,
               help='build-bsd system-packages provenance for latest-built')
p.add_argument('--authorized-key', type=Path, required=True)
a = p.parse_args()
b = a.work.resolve()
if not b.is_relative_to('/usr/obj') or b.exists():
    p.error('--work must be a new directory under /usr/obj')
try:
    package_archives, package_evidence = verified_worker_packages(a.package_set_result)
    source_evidence = verify_staged_source(a.source_root, a.source_provenance)
    base_repository_evidence = verify_base_repository(
        source_evidence, a.source_provenance, a.base_repository_provenance)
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
copy_staged_base(a.source_root, r, copy)
for name in ['hostname', 'ifconfig', 'route', 'ps', 'kill', 'rm', 'chmod', 'chown', 'tar']:
    os.link(r / 'rescue/rescue', r / 'rescue' / name)
package_install_evidence = install_base_then_worker_packages(
    a.pkg_static, r, base_repository_evidence['repository_root'], package_archives)
kernel_evidence = copy_staged_kernel_tree(a.source_root, r)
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
(r/'etc/rc.conf').write_text(prejoin_rc_conf())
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
manifest = {'scope':'source-bound staged base and provenance-classified package archives; plane off; experimental worker',
 'package_set_result':str(a.package_set_result.resolve()),
 'package_set':package_evidence,
 'source_provenance':source_evidence,
 'base_repository':base_repository_evidence,
 'package_install':package_install_evidence,
 'kernel':kernel_evidence,
 'files':{str(f.relative_to(r)):hashlib.file_digest(f.open('rb'),'sha256').hexdigest() for f in r.rglob('*') if f.is_file() and not f.is_symlink()}}
(b / 'inputs.json').write_text(json.dumps(manifest,indent=2) + '\n')
subprocess.run(['makefs','-t','ffs','-o','version=2','-s','6g','-F',str(b/'ownership.mtree'),str(b/'root.ufs'),str(r)],check=True)
subprocess.run(['mkimg','-s','gpt','-b',str(r/'boot/pmbr'),'-p','freebsd-boot:='+str(r/'boot/gptboot'),'-p','freebsd-ufs:='+str(b/'root.ufs'),'-o',str(b/'guest.img')],check=True)
