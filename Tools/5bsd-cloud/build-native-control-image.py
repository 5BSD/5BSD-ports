#!/usr/bin/env python3.12
"""Construct a disposable source-bound native control-plane image, never boot it."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess

from native_control_install import install_control_packages
from native_control_package_set import verify_set
from worker_base_repository import verify_base_repository
from worker_kernel import copy_staged_kernel_tree
from worker_mtree import (apply_metalog_ownership, copy_staged_root,
                          parse_root_size_gib, read_metalog_owners,
                          set_worker_root_shell, write_root_ownership_mtree)
from worker_provenance import verify_staged_source
from worker_rootfs import link_rescue_commands


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def copy(src, dst):
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    shutil.copyfile(src, dst)
    dst.chmod(src.stat().st_mode & 0o7777)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('work', 'ports', 'source-root', 'source-provenance',
                'base-repository-provenance', 'package-set-result', 'selection', 'authorized-key'):
        parser.add_argument('--' + arg, type=Path, required=True)
    parser.add_argument('--pkg-static', type=Path, default=Path('/usr/local/sbin/pkg-static'))
    parser.add_argument('--root-size-gib', type=parse_root_size_gib, default=16)
    parser.add_argument('--ssh-port', type=int, default=22242)
    parser.add_argument('--local-workdisk', action='store_true',
                        help='allow local paths beneath mounted /mnt/workdisk in disposable builder')
    parser.add_argument('--source-root-receipt-path',
                        help='canonical /usr/obj stage path when source root is a verified local copy')
    parser.add_argument('--local-ports-root', type=Path,
                        help='exact port-input copy under mounted /mnt/workdisk')
    args = parser.parse_args()
    work = args.work.absolute()
    if work.is_symlink() or work.resolve() != work or work.exists():
        parser.error('new real work directory required')
    if args.local_workdisk:
        disk = Path('/mnt/workdisk')
        if not os.path.ismount(disk) or not work.is_relative_to(disk) or work == disk:
            parser.error('local work requires mounted /mnt/workdisk and a child work path')
        if not args.source_root.resolve(strict=True).is_relative_to(disk):
            parser.error('local work requires a stage copy under /mnt/workdisk')
        if not args.source_root_receipt_path:
            parser.error('local stage copy requires its canonical receipt stage path')
        if not args.local_ports_root:
            parser.error('local work requires a verified local ports input copy')
    elif not work.is_relative_to('/usr/obj'):
        parser.error('work must be under /usr/obj unless local workdisk is selected')
    ports = args.ports.resolve(strict=True)
    if not ports.is_relative_to('/usr/obj'):
        parser.error('ports must be under /usr/obj')
    if not 1024 <= args.ssh_port <= 65535:
        parser.error('unprivileged SSH port required')
    if args.authorized_key.is_symlink() or not args.authorized_key.is_file():
        parser.error('authorized key must be a regular file')
    tools = ports / 'Tools/5bsd-cloud'
    prep_path = tools / 'prepare-native-control-packages.py'
    if args.local_workdisk:
        local_tools = Path(os.environ.get('5BSD_NATIVE_TOOLS_ROOT', ''))
        if (not local_tools.is_absolute() or not local_tools.is_relative_to('/mnt/workdisk') or
                sha(local_tools / prep_path.name) != sha(prep_path)):
            parser.error('validated local module bootstrap required')
        prep_path = local_tools / prep_path.name
    package_report = json.loads(args.package_set_result.read_text())
    if sha(prep_path) != package_report.get('preparer_sha256'):
        parser.error('package preparer changed since set was prepared')
    prep = module(prep_path, 'native_cp_preparer')
    closure_path = Path('/usr/src/tools/build/capimage/package_closure.py')
    if sha(closure_path) != package_report.get('closure_helper_sha256'):
        parser.error('package closure helper changed since set was prepared')
    closure = module(closure_path, 'native_cp_closure')
    archives, package_evidence = verify_set(args.package_set_result, args.selection, ports,
                                            prep.validate, closure, local_ports_root=args.local_ports_root)
    source = verify_staged_source(args.source_root, args.source_provenance,
                                  receipt_stage_root=args.source_root_receipt_path)
    repository = verify_base_repository(source, args.source_provenance, args.base_repository_provenance)
    os.umask(0o077)
    work.mkdir(mode=0o700)
    root = work / 'root'
    report = {'result': 'RUNNING', 'scope': 'disposable source-bound native control-plane image; no boot, runtime, cluster or conformance qualification'}
    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    save()
    try:
        owners, kinds, modes, _, _, _ = read_metalog_owners(
            args.source_root / 'METALOG', args.source_root / 'etc/master.passwd',
            args.source_root / 'etc/group')
        copy_staged_root(args.source_root, root, owners, modes, copy)
        apply_metalog_ownership(root, owners, kinds, modes)
        link_rescue_commands(root)
        install = install_control_packages(args.pkg_static, root, repository['repository_root'], archives)
        # Package installation can replace configuration files; apply the lab
        # login shell afterwards and rebuild the matching password databases.
        master = root / 'etc/master.passwd'
        set_worker_root_shell(master)
        subprocess.run(['pwd_mkdb', '-p', '-d', str(root / 'etc'), str(master)], check=True)
        kernel = copy_staged_kernel_tree(args.source_root, root)
        (root / 'root/.ssh').mkdir(parents=True, exist_ok=True)
        (root / 'root/.ssh').chmod(0o700)
        copy(args.authorized_key, root / 'root/.ssh/authorized_keys')
        (root / 'root/.ssh/authorized_keys').chmod(0o600)
        for key in (root / 'etc/ssh').glob('ssh_host_*'):
            key.unlink()
        subprocess.run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-f',
                        str(root / 'etc/ssh/ssh_host_ed25519_key')], check=True,
                       stdout=subprocess.DEVNULL)
        hostkey = (root / 'etc/ssh/ssh_host_ed25519_key.pub').read_text().split()
        if len(hostkey) < 2 or hostkey[0] != 'ssh-ed25519':
            raise ValueError('generated host public key invalid')
        (work / 'known_hosts').write_text(f'[127.0.0.1]:{args.ssh_port} {hostkey[0]} {hostkey[1]}\n')
        (root / 'etc/ssh/sshd_config').write_text(
            'HostKey /etc/ssh/ssh_host_ed25519_key\nPermitRootLogin prohibit-password\n'
            'PasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM no\n'
            'AuthorizedKeysFile .ssh/authorized_keys\nSubsystem sftp internal-sftp\n')
        (root / 'etc/rc.conf').write_text(
            'hostname="5bsd-native-control-plane"\nifconfig_vtnet0="DHCP"\n'
            'ifconfig_vtnet1="up"\nifconfig_vtnet1_alias0="inet 172.30.56.1/24"\n'
            'sshd_enable="YES"\nntpd_enable="YES"\n')
        (root / 'etc/fstab').write_text('/dev/vtbd0p2 / ufs rw 1 1\n')
        (root / 'etc/resolv.conf').write_text('nameserver 10.0.2.3\n')
        (root / 'tests').mkdir(exist_ok=True)
        (root / 'tests/5bsd-cloud-disposable').write_text('native control-plane lab only\n')
        generated = {'etc/rc.conf', 'etc/fstab', 'etc/resolv.conf',
                     'root/.ssh', 'root/.ssh/authorized_keys', 'tests', 'tests/5bsd-cloud-disposable',
                     'etc/ssh/ssh_host_ed25519_key', 'etc/ssh/ssh_host_ed25519_key.pub'}
        generated.update('rescue/' + n for n in ('hostname', 'ifconfig', 'route', 'ps', 'kill', 'rm', 'chmod', 'chown', 'tar'))
        write_root_ownership_mtree(root, args.source_root / 'METALOG', root / 'etc/master.passwd',
                                   root / 'etc/group', archives, generated, work / 'ownership.mtree')
        if verify_staged_source(args.source_root, args.source_provenance,
                                receipt_stage_root=args.source_root_receipt_path) != source:
            raise ValueError('source stage changed during image construction')
        if verify_base_repository(source, args.source_provenance, args.base_repository_provenance) != repository:
            raise ValueError('base repository changed during image construction')
        _, final_package_evidence = verify_set(args.package_set_result, args.selection, ports,
                                               prep.validate, closure, local_ports_root=args.local_ports_root)
        if final_package_evidence != package_evidence:
            raise ValueError('control package set changed during image construction')
        subprocess.run(['makefs', '-Z', '-t', 'ffs', '-o', 'version=2', '-s',
                        f'{args.root_size_gib}g', '-F', str(work / 'ownership.mtree'),
                        str(work / 'root.ufs'), str(root)], check=True)
        subprocess.run(['mkimg', '-s', 'gpt', '-b', str(root / 'boot/pmbr'),
                        '-p', 'freebsd-boot:=' + str(root / 'boot/gptboot'),
                        '-p', 'freebsd-ufs:=' + str(work / 'root.ufs'),
                        '-o', str(work / 'guest.img')], check=True)
        report.update(result='BUILT_NOT_BOOTED', source_provenance=source, base_repository=repository,
                      packages=package_evidence, package_install=install, kernel=kernel,
                      builder_sha256=sha(__file__), known_hosts_sha256=sha(work / 'known_hosts'),
                      guest_image_sha256=sha(work / 'guest.img'))
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    save()
    print(json.dumps(report, indent=2))
    return int(report['result'] != 'BUILT_NOT_BOOTED')


if __name__ == '__main__':
    raise SystemExit(main())
