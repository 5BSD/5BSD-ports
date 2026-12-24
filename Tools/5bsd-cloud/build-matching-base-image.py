#!/usr/bin/env python3.12
"""Assemble a disposable normal-boot lab image from a verified matching-base copy.

Consumes maintained base staging outputs; never builds/publishes/installs base.
Unsigned lab inputs do not establish verified boot or capability enforcement.
"""
import argparse
import hashlib
import importlib.util
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--authorized-key', type=Path, required=True)
    parser.add_argument('--hostname', required=True)
    parser.add_argument('--cluster-address', required=True, help='private IPv4 interface/prefix')
    parser.add_argument('--ufs-softupdates', choices=('disabled', 'enabled'), default='disabled',
                        help='explicit lab filesystem setting; default preserves existing images')
    parser.add_argument('--root-size-gib', type=int, default=12,
                        help='initial UFS size in GiB (8-128); avoids later guest disk growth')
    args = parser.parse_args()
    if not 8 <= args.root_size_gib <= 128:
        parser.error('root size must be between 8 and 128 GiB')
    base, work = args.base.resolve(), args.work.resolve()
    for path in (base, work):
        if not path.is_relative_to('/usr/obj') or re.search(r'[\s\\,]', str(path)):
            parser.error('base and new work must be simple paths under /usr/obj')
    if work.exists():
        parser.error('work directory must be new')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', args.hostname):
        parser.error('invalid lab hostname')
    address = ipaddress.IPv4Interface(args.cluster_address)
    if not address.ip.is_private or address.ip.is_loopback:
        parser.error('private non-loopback cluster address required')
    key = args.authorized_key.read_text().strip()
    if '\n' in key or not re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/]+={0,2}(?: [^\r\n]*)?', key):
        parser.error('one Ed25519 public key required')
    proof = json.loads((base/'result.json').read_text())
    if proof['result'] != 'PREPARED_NOT_BOOTED':
        parser.error('prepared matching-base proof required')
    for name, field in [('base.mtree','metalog_sha256'), ('files-sha256.json','payload_hashes_sha256')]:
        if digest(base/name) != proof[field]:
            parser.error('base evidence changed: '+name)
    helper = Path('/usr/src/tools/build/bazel/directory_metadata.py')
    spec = importlib.util.spec_from_file_location('metadata', helper)
    metadata = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(metadata)
    entries = dict(metadata.records((base/'base.mtree').read_text()))
    hashes = json.loads((base/'files-sha256.json').read_text())
    root = base/'root'
    seen = {}
    for logical, attrs in entries.items():
        rel = PurePosixPath(logical)
        if rel.is_absolute() or '..' in rel.parts or re.search(r'[\s\\]',logical):
            raise ValueError('unsafe manifest path')
        source = root/logical
        if logical != '.' and not source.parent.resolve().is_relative_to(root):
            raise ValueError('base parent escapes root: '+logical)
        st = source.lstat()
        kind = attrs['type']
        if kind == 'file':
            if not stat.S_ISREG(st.st_mode):
                raise ValueError('base file type changed: '+logical)
            identity = (st.st_dev,st.st_ino)
            checksum = seen.get(identity)
            if checksum is None:
                checksum = digest(source)
                seen[identity] = checksum
            if checksum != hashes[logical]:
                raise ValueError('base file bytes changed: '+logical)
            attrs['contents'] = str(source)
        elif kind == 'link':
            if not stat.S_ISLNK(st.st_mode) or os.readlink(source) != attrs['link']:
                raise ValueError('base link changed: '+logical)
        elif kind != 'dir' or not stat.S_ISDIR(st.st_mode):
            raise ValueError('base directory type changed: '+logical)
    required_gib = 2 * args.root_size_gib + 3
    if shutil.disk_usage(work.parent).free < required_gib*1024**3:
        parser.error(f'{required_gib} GiB image headroom required')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    overlay = work/'overlay'
    overlay.mkdir()
    shutil.copyfile(__file__, work/'builder.py')
    report = {'result':'BUILDING', 'source_commit':proof['source_commit'],
              'base_proof_sha256':digest(base/'result.json'),
              'builder_sha256':digest(Path(__file__)), 'metadata_parser_sha256':digest(helper),
              'scope':'Unsigned normal-boot disposable lab image; no boot, runtime, signature or conformance qualification',
              'hostname':args.hostname, 'cluster_address':str(address), 'overlays':{},
              'ufs_softupdates_requested':args.ufs_softupdates, 'root_size_gib':args.root_size_gib}
    def save():
        (work/'inputs.json').write_text(json.dumps(report,indent=2)+'\n')
    save()
    def directory(path, mode):
        entries['./'+path] = dict(type='dir',uname='root',gname='wheel',mode=mode)
    def content(path, data, mode='0644'):
        target = overlay/path
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(data.encode() if isinstance(data,str) else data)
        entries['./'+path] = dict(type='file',uname='root',gname='wheel',mode=mode,contents=str(target),size=str(target.stat().st_size))
        report['overlays'][path] = dict(sha256=digest(target), mode=mode)
    try:
        directory('root/.ssh','0700')
        directory('tests','0755')
        content('root/.ssh/authorized_keys',key+'\n','0600')
        content('tests/5bsd-cloud-disposable','matching-base Kubernetes lab\n')
        content('etc/fstab','/dev/vtbd0p2 / ufs rw 1 1\n')
        content('etc/rc.conf',f'hostname="{args.hostname}"\nifconfig_vtnet0="inet 10.0.2.15 netmask 255.255.255.0"\nifconfig_vtnet1="inet {address}"\ndefaultrouter="10.0.2.2"\nsshd_enable="YES"\nsshd_rsa_enable="NO"\nsshd_ecdsa_enable="NO"\nsendmail_enable="NONE"\n')
        content('etc/resolv.conf','nameserver 10.0.2.3\n')
        content('boot/loader.conf','console="comconsole"\ncomconsole_speed="115200"\nautoboot_delay="2"\n')
        content('etc/ssh/sshd_config','Port 22\nHostKey /etc/ssh/ssh_host_ed25519_key\nPermitRootLogin prohibit-password\nPubkeyAuthentication yes\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM yes\nSubsystem sftp internal-sftp\n')
        hostkey = work/'ssh_host_ed25519_key'
        subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(hostkey)],check=True)
        content('etc/ssh/ssh_host_ed25519_key',hostkey.read_bytes(),'0600')
        content('etc/ssh/ssh_host_ed25519_key.pub',Path(str(hostkey)+'.pub').read_bytes())
        manifest = work/'image.mtree'
        manifest.write_text('#mtree 2.0\n'+'\n'.join(path+' '+' '.join(k+'='+v for k,v in attrs.items()) for path,attrs in sorted(entries.items()))+'\n')
        report['manifest_sha256'] = digest(manifest)
        commands = [
            ['makefs','-t','ffs','-o',
             'version=2,softupdates=1' if args.ufs_softupdates == 'enabled' else 'version=2','-s',f'{args.root_size_gib}g','-N',str(root/'etc'),str(work/'root.ufs'),str(manifest)],
            ['mkimg','-s','gpt','-b',str(root/'boot/pmbr'),'-p','freebsd-boot:='+str(root/'boot/gptboot'),'-p','freebsd-ufs:='+str(work/'root.ufs'),'-o',str(work/'guest.img')]]
        report['commands'] = commands
        save()
        for index, command in enumerate(commands):
            with (work/f'build-{index}.log').open('wb') as log:
                subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
            if index == 0:
                observed = subprocess.check_output(['dumpfs', '-s', str(work/'root.ufs')], text=True)
                (work/'ufs-superblock.txt').write_text(observed)
                flags = [line.split()[1:] for line in observed.splitlines() if line.startswith('flags\t')]
                if len(flags) != 1 or ('soft-updates' in flags[0]) != (args.ufs_softupdates == 'enabled'):
                    raise ValueError('UFS soft updates readback differs from requested setting')
                report['ufs_superblock_sha256'] = digest(work/'ufs-superblock.txt')
                report['ufs_softupdates_verified'] = args.ufs_softupdates
                save()
        report.update(result='IMAGE_BUILT_NOT_BOOTED', image_size=(work/'guest.img').stat().st_size)
    except Exception as error:
        report.update(result='FAIL',error=type(error).__name__+': '+str(error))
        raise
    finally:
        save()
    print(json.dumps({'result':report['result'],'work':str(work)}))


if __name__ == '__main__':
    main()
