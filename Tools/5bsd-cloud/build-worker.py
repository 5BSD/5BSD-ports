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
from worker_boot_config import (DEFAULT_PAUSE_IMAGE, parse_pause_image,
                                prejoin_rc_conf, prejoin_sysctl_conf)
from worker_mtree import (apply_metalog_ownership, copy_staged_root,
                          append_generated_file, ensure_generated_directories,
                          parse_root_size_gib, read_metalog_owners,
                          set_generated_mode, set_worker_root_shell,
                          worker_generated_ownership,
                          write_generated_file, write_root_ownership_mtree)
from worker_rootfs import (link_rescue_commands, verify_root_copy_receipt,
                           write_root_copy_receipt)
from worker_image_receipt import discard_image_outputs, write_image_receipt

BUILDER_INPUTS = (
    'build-worker.py', 'worker_kernel.py', 'worker_packages.py',
    'worker_base_repository.py', 'worker_provenance.py', 'worker_boot_config.py',
    'worker_mtree.py', 'worker_rootfs.py', 'worker_package_build_provenance.py',
    'crio_build_provenance.py', 'crio_full_source_gate.py', 'guest-worker.sh',
    'worker_image_receipt.py',
)


def builder_input_hashes():
    hashes = {}
    for name in BUILDER_INPUTS:
        source = Path(__file__).with_name(name)
        if source.is_symlink() or not source.is_file():
            raise ValueError('missing or indirect worker builder input: ' + name)
        with source.open('rb') as stream:
            hashes[name] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return hashes

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--package-set-result', type=Path, required=True)
p.add_argument('--pkg-static', type=Path, default=Path('/usr/local/sbin/pkg-static'))
p.add_argument('--source-root', type=Path, required=True)
p.add_argument('--source-provenance', type=Path, required=True,
               help='build-bsd source-provenance.json for --source-root')
p.add_argument('--source-root-receipt-path',
               help='canonical /usr/obj stage path named in the receipt when source-root is a verified local copy')
p.add_argument('--local-ports-root',
               help='verified local copy of the ports root under /mnt/workdisk')
p.add_argument('--base-repository-provenance', type=Path, required=True,
               help='build-bsd system-packages provenance for latest-built')
p.add_argument('--base-repository-link', default='latest-built', choices=('latest-built', 'candidate-built'),
               help='repository link the receipt must match; candidate-built for an unpublished candidate (latest-built is never moved for it)')
p.add_argument('--authorized-key', type=Path, required=True)
p.add_argument('--hostname', required=True,
               help='unique DNS-label hostname to install in the worker image')
p.add_argument('--cluster-ip',
               help='lab-only vtnet1 worker address in 172.30.55.0/24 or 172.30.56.0/24')
p.add_argument('--local-workdisk', action='store_true',
               help='allow --work and --source-root under a mounted local /mnt/workdisk in the disposable builder VM')
p.add_argument('--resume-root', action='store_true',
               help='resume a verified root copy recorded in root-copy.json')
p.add_argument('--pause-image', default=DEFAULT_PAUSE_IMAGE, type=parse_pause_image,
               help='digest-pinned pause image reference for crio.conf; use a locally served '
                    'reference (for example 127.0.0.1:5000/5bsd/pause@sha256:...) when the lab '
                    'has no route to the default registry')
p.add_argument('--root-size-gib', type=parse_root_size_gib, default=16,
               help='bounded UFS image size in GiB (6..64; default 16)')
a = p.parse_args()
try:
    builder_inputs = builder_input_hashes()
    prejoin_rc_conf(a.hostname, a.cluster_ip)
except (OSError, ValueError) as error:
    p.error(str(error))
work_input = a.work.absolute()
if work_input.is_symlink():
    p.error('--work must be a real path under /usr/obj or the mounted local work disk')
b = work_input.resolve()
if a.local_workdisk:
    local_workdisk = Path('/mnt/workdisk')
    if not os.path.ismount(local_workdisk):
        p.error('--local-workdisk requires /mnt/workdisk to be a mounted local filesystem')
    if work_input != b or not b.is_relative_to(local_workdisk):
        p.error('--local-workdisk requires --work under /mnt/workdisk')
elif not b.is_relative_to('/usr/obj'):
    p.error('--work must be under /usr/obj unless --local-workdisk is set')
if b.exists() and not a.resume_root:
    p.error('--work must be new unless --resume-root is specified')
try:
    package_archives, package_evidence = verified_worker_packages(
        a.package_set_result, local_ports_root=a.local_ports_root)
    if a.local_workdisk and not a.source_root.resolve(strict=True).is_relative_to('/mnt/workdisk'):
        p.error('--local-workdisk requires --source-root under /mnt/workdisk')
    source_evidence = verify_staged_source(
        a.source_root, a.source_provenance,
        receipt_stage_root=a.source_root_receipt_path)
    base_repository_evidence = verify_base_repository(
        source_evidence, a.source_provenance, a.base_repository_provenance,
        link_name=a.base_repository_link)
except (ValueError, KeyError, OSError) as error:
    p.error(str(error))

def copy(src, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    shutil.copyfile(src, dst)
    dst.chmod(Path(src).stat().st_mode & 0o7777)
    return str(dst)
b.mkdir(mode=0o700, parents=True, exist_ok=True)
# A resumed build rewrites inputs.json: first remove the image, its receipt and
# the old inputs, so that a build that fails later leaves no old image beside
# new inputs (E5-3 review 1 M3).  A new work directory has none of them.
discard_image_outputs(b)
if (b / 'inputs.json').exists():
    (b / 'inputs.json').unlink()
r = b / 'root'
copy_receipt = b / 'root-copy.json'
if a.resume_root:
    if not r.is_dir():
        p.error('--resume-root requires root/ and a regular root-copy.json')
    try:
        verify_root_copy_receipt(copy_receipt, source_evidence)
    except (ValueError, OSError, json.JSONDecodeError) as error:
        p.error(str(error))
else:
    try:
        staged_owners, staged_kinds, staged_modes, _, _, _ = read_metalog_owners(
            a.source_root / 'METALOG', a.source_root / 'etc/master.passwd',
            a.source_root / 'etc/group')
        copy_staged_root(a.source_root, r, staged_owners, staged_modes, copy)
    except (OSError, ValueError) as error:
        p.error('cannot copy authoritative staged base paths: ' + str(error))
    write_root_copy_receipt(copy_receipt, source_evidence)
# copytree preserves file contents and modes, but not target uid/gid. Restore
# ownership from the exact staged base METALOG before package overlays.
try:
    base_owners, base_kinds, base_modes, _, _, _ = read_metalog_owners(
        a.source_root / 'METALOG', r / 'etc/master.passwd', r / 'etc/group')
    apply_metalog_ownership(r, base_owners, base_kinds, base_modes)
except (OSError, ValueError) as error:
    p.error('cannot establish complete staged base ownership: ' + str(error))
link_rescue_commands(r)
package_install_evidence = install_base_then_worker_packages(
    a.pkg_static, r, base_repository_evidence['repository_root'], package_archives)
# pkg may restore a staged master.passwd while installing base packages. Set
# the disposable worker's login shell afterward so pkg cannot undo it or leave
# a .pkgsave file containing the pre-install edit.
master = r / 'etc/master.passwd'
set_worker_root_shell(master)
subprocess.run(['pwd_mkdb', '-p', '-d', str(r / 'etc'), str(master)], check=True)
kernel_evidence = copy_staged_kernel_tree(a.source_root, r)
generated_paths, generated_metadata, generated_hardlinks = worker_generated_ownership()
ensure_generated_directories(r, generated_metadata)
copy(a.authorized_key, r / 'root/.ssh/authorized_keys')
(r / 'root/.ssh/authorized_keys').chmod(0o600)
# No staged private host key is used.
for key in (r / 'etc/ssh').glob('ssh_host_*'): key.unlink()
subprocess.run(['ssh-keygen','-t','ed25519','-N','','-f',str(r/'etc/ssh/ssh_host_ed25519_key')], check=True, stdout=subprocess.DEVNULL)
set_generated_mode(r / 'etc/ssh/ssh_host_ed25519_key', 0o600)
set_generated_mode(r / 'etc/ssh/ssh_host_ed25519_key.pub', 0o644)
(r / 'etc/ssh/sshd_config').write_text('HostKey /etc/ssh/ssh_host_ed25519_key\nPermitRootLogin prohibit-password\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM no\nAuthorizedKeysFile .ssh/authorized_keys\nSubsystem sftp internal-sftp\n')
write_generated_file(r / 'etc/resolv.conf', 'nameserver 10.0.2.3\n')
write_generated_file(r / 'etc/fstab', '/dev/vtbd0p2 / ufs rw 1 1\n')
write_generated_file(r / 'usr/local/etc/containers/policy.json', '{"default":[{"type":"insecureAcceptAnything"}]}\n')
write_generated_file(r / 'usr/local/etc/containers/storage.conf', '[storage]\ndriver="vfs"\ngraphroot="/var/db/containers/storage"\nrunroot="/var/run/containers/storage"\n')
write_generated_file(r / 'usr/local/etc/containers/registries.conf', 'unqualified-search-registries=[]\n')
write_generated_file(r / 'usr/local/etc/crio/crio.conf', '''[crio]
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
pause_image = "'''+a.pause_image+'''"
[crio.network]
network_dir = "/usr/local/etc/cni/net.d"
plugin_dirs = ["/usr/local/libexec/cni"]
''')
# join-worker.py, guest-worker.sh and the lab checks refuse a guest without this
# marker. Every image this builder produces is a disposable lab worker.
write_generated_file(r / 'tests/5bsd-cloud-disposable', 'disposable 5BSD Kubernetes lab worker\n')
write_generated_file(r / 'usr/local/etc/crictl.yaml', 'runtime-endpoint: unix:///var/run/crio/crio.sock\ntimeout: 60\n')
write_generated_file(r / 'etc/rc.conf', prejoin_rc_conf(a.hostname, a.cluster_ip))
sysctl_conf = r/'etc/sysctl.conf'
sysctl_conf.write_text(prejoin_sysctl_conf(
    sysctl_conf.read_text() if sysctl_conf.exists() else '',
    enable_ipv4_forwarding=a.cluster_ip is not None))
copy(Path(__file__).with_name('guest-worker.sh'), r / 'tests/guest-oci-smoke.sh')
append_generated_file(
    r / 'boot/loader.conf',
    'linprocfs_load="YES"\nlinsysfs_load="YES"\nvirtio_random_load="YES"\nkern.racct.enable="1"\n')
try:
    write_root_ownership_mtree(
        r, a.source_root / 'METALOG', r / 'etc/master.passwd', r / 'etc/group',
        package_archives, generated_paths, b / 'ownership.mtree',
        generated_metadata=generated_metadata,
        generated_hardlinks=generated_hardlinks)
except (OSError, ValueError) as error:
    p.error('cannot establish complete worker image ownership: ' + str(error))
manifest = {'scope':'source-bound staged base and provenance-classified package archives; experimental worker; capability plane state is reported by the booted kernel, not asserted here',
 'worker_boot_config_sha256':hashlib.file_digest(Path(__file__).with_name('worker_boot_config.py').open('rb'),'sha256').hexdigest(),
 'builder_inputs_sha256':builder_inputs,
 'package_set_result':str(a.package_set_result.resolve()),
 'package_set':package_evidence,
 'source_provenance':source_evidence,
 'base_repository':base_repository_evidence,
 'package_install':package_install_evidence,
 'kernel':kernel_evidence,
 'root_copy_receipt':str(copy_receipt.resolve()),
 'root_copy_receipt_sha256':hashlib.file_digest(copy_receipt.open('rb'),'sha256').hexdigest(),
 'resumed_root_copy':a.resume_root,
 'hostname':a.hostname,
 'pause_image':a.pause_image,
 'cluster_ip':a.cluster_ip,
 'root_size_gib':a.root_size_gib,
 'linux_elf_fallback_brand':3,
 'files':{str(f.relative_to(r)):hashlib.file_digest(f.open('rb'),'sha256').hexdigest() for f in r.rglob('*') if f.is_file() and not f.is_symlink()}}
(b / 'inputs.json').write_text(json.dumps(manifest,indent=2) + '\n')
subprocess.run(['makefs','-Z','-t','ffs','-o','version=2','-s',f'{a.root_size_gib}g','-F',str(b/'ownership.mtree'),str(b/'root.ufs'),str(r)],check=True)
subprocess.run(['mkimg','-s','gpt','-b',str(r/'boot/pmbr'),'-p','freebsd-boot:='+str(r/'boot/gptboot'),'-p','freebsd-ufs:='+str(b/'root.ufs'),'-o',str(b/'guest.img')],check=True)
# The receipt binds guest.img to this inputs.json and the staged kernel; written
# last and atomically, so only a completed build has one (worker_image_provenance.py).
write_image_receipt(b, kernel_evidence['sha256'])
