#!/usr/bin/env python3.12
"""Exercise owner provenance and mtree escaping for disposable worker images."""
import json
import os
import ast
from pathlib import Path
import io
import shutil
import subprocess
import tempfile
import tarfile

from worker_mtree import (apply_metalog_ownership, mtree_quote,
                          copy_staged_root, parse_root_size_gib,
                          package_archive_owners, read_metalog_owners,
                          append_generated_file, ensure_generated_directories,
                          set_generated_mode, set_worker_root_shell,
                          worker_generated_ownership,
                          write_generated_file,
                          write_root_ownership_mtree)


assert mtree_quote('space name') == r'space\040name'
assert mtree_quote(r'back\slash') == r'back\134slash'
assert mtree_quote(b'bad\xffname') == r'bad\377name'
def fails(call, fragment):
    try:
        call()
    except ValueError as error:
        assert fragment in str(error), str(error)
    else:
        raise AssertionError('expected ValueError containing ' + fragment)


assert parse_root_size_gib('6') == 6
assert parse_root_size_gib('64') == 64
generated_paths, generated_metadata, generated_hardlinks = worker_generated_ownership()
assert generated_metadata['etc/fstab'] == ('file', 0o644)
assert generated_metadata['etc/resolv.conf'] == ('file', 0o644)
assert generated_metadata['etc/rc.conf'] == ('file', 0o644)
assert generated_metadata['tmp'] == ('dir', 0o1777)
assert generated_hardlinks['rescue/hostname'] == 'rescue/rescue'
assert set(generated_metadata) | set(generated_hardlinks) <= generated_paths
with tempfile.TemporaryDirectory(prefix='worker-generated-modes-') as temp:
    root = Path(temp)
    (root / 'root').mkdir()
    (root / 'etc').mkdir()
    (root / 'etc/ssh').mkdir()
    (root / 'boot').mkdir()
    (root / 'var').mkdir()
    (root / 'usr/local/etc').mkdir(parents=True)
    old_umask = os.umask(0o077)
    try:
        ensure_generated_directories(root, generated_metadata)
        assert (root / 'tmp').stat().st_mode & 0o7777 == 0o1777
        assert (root / 'usr/local/etc/crio').stat().st_mode & 0o7777 == 0o755
        write_generated_file(root / 'etc/fstab', 'fstab\n')
        append_generated_file(root / 'boot/loader.conf', 'kernel="test"\n')
        assert (root / 'etc/fstab').stat().st_mode & 0o7777 == 0o644
        assert (root / 'boot/loader.conf').stat().st_mode & 0o7777 == 0o644
        assert (root / 'boot/loader.conf').read_text() == 'kernel="test"\n'
        # ssh-keygen creates its public key with 0644 masked by umask 077;
        # normalize both externally-created files to declared image modes.
        key = root / 'etc/ssh/ssh_host_ed25519_key'
        subprocess.run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-f', str(key)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert (root / 'etc/ssh/ssh_host_ed25519_key.pub').stat().st_mode & 0o7777 == 0o600
        set_generated_mode(key, 0o600)
        set_generated_mode(Path(str(key) + '.pub'), 0o644)
        assert key.stat().st_mode & 0o7777 == 0o600
        assert Path(str(key) + '.pub').stat().st_mode & 0o7777 == 0o644
        (root / 'var/db').chmod(0o700)
        ensure_generated_directories(root, generated_metadata)
        assert (root / 'var/db').stat().st_mode & 0o7777 == 0o700
    finally:
        os.umask(old_umask)
for invalid_size in ('5', '65', '1.5', '-1', '16g'):
    fails(lambda value=invalid_size: parse_root_size_gib(value), '6 through 64')

# Package installation restores the staged master.passwd. Apply the worker's
# root-shell override afterward, so the package manager does not preserve the
# earlier edit in a .pkgsave file.
with tempfile.TemporaryDirectory(prefix='worker-passwd-order-') as temp:
    passwd = Path(temp) / 'master.passwd'
    packaged = 'root:*:0:0::0:0:Charlie &:/root:/bin/csh\nuser:*:1000:1000::0:0:User:/home/user:/bin/sh\n'
    passwd.write_text(packaged)
    passwd.chmod(0o600)
    # Model pkg restoring the base package's copy after an earlier local edit.
    passwd.write_text(packaged)
    set_worker_root_shell(passwd)
    root_line = next(line for line in passwd.read_text().splitlines()
                     if line.startswith('root:'))
    assert root_line.endswith(':/bin/sh')
    assert passwd.stat().st_mode & 0o7777 == 0o600
    assert not Path(str(passwd) + '.pkgsave').exists()
    passwd.write_text('daemon:*:1:1::0:0:daemon:/nonexistent:/usr/sbin/nologin\n')
    fails(lambda: set_worker_root_shell(passwd), 'exactly one root')

# Keep the integration ordering covered: package installation must precede
# the passwd edit and pwd_mkdb invocation in the production worker builder.
builder = Path(__file__).with_name('build-worker.py')
tree = ast.parse(builder.read_text())
call_lines = {}
for node in ast.walk(tree):
    if isinstance(node, ast.Call):
        name = (node.func.id if isinstance(node.func, ast.Name) else
                node.func.attr if isinstance(node.func, ast.Attribute) else None)
        if name in ('install_base_then_worker_packages', 'set_worker_root_shell', 'run'):
            call_lines.setdefault(name, []).append(node.lineno)
assert min(call_lines['install_base_then_worker_packages']) < min(call_lines['set_worker_root_shell'])
pwd_mkdb_lines = [node.lineno for node in ast.walk(tree)
                  if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr == 'run' and isinstance(node.args[0], ast.List)
                  and any(isinstance(item, ast.Constant) and item.value == 'pwd_mkdb'
                          for item in node.args[0].elts)]
assert pwd_mkdb_lines and min(call_lines['set_worker_root_shell']) < min(pwd_mkdb_lines)


with tempfile.TemporaryDirectory(prefix='worker-mtree-') as temp:
    root = Path(temp) / 'root'
    root.mkdir()
    uid, gid = os.getuid(), 0
    (root / 'etc').mkdir()
    (root / 'etc/master.passwd').write_text(
        f'root:*:{uid}:0::0:0:root:/root:/bin/sh\n'
        f'capability:*:{uid}:1::0:0:capability:/nonexistent:/usr/sbin/nologin\n')
    (root / 'etc/group').write_text(f'wheel:*:{gid}:root\ncapability:*:{gid}:\n')
    (root / 'etc/bsdextension').mkdir()
    (root / 'etc/bsdextension').chmod(0o700)
    os.chown(root / 'etc/bsdextension', uid, gid)
    (root / 'etc/bsdextension/policy').write_text('policy\n')
    os.chown(root / 'etc/bsdextension/policy', uid, gid)
    (root / 'etc/bsdextension/policy').chmod(0o600)
    (root / 'etc/setuid-helper').write_text('privileged\n')
    os.chown(root / 'etc/setuid-helper', uid, gid)
    (root / 'etc/setuid-helper').chmod(0o4755)
    (root / 'etc/immutable').write_text('immutable\n')
    os.chown(root / 'etc/immutable', uid, gid)
    (root / 'etc/immutable').chmod(0o444)
    (root / 'boot').mkdir()
    os.chown(root / 'boot', uid, gid)
    (root / 'tmp').mkdir()
    os.chown(root / 'tmp', uid, gid)
    (root / 'tmp').chmod(0o1777)
    metalog = root / 'METALOG'
    metalog.write_text(
        f'. type=dir uname=root gname=wheel mode=0755\n'
        f'./etc type=dir uname=root gname=wheel mode=0755\n'
        f'./etc/master.passwd type=file uname=root gname=wheel mode=0600\n'
        f'./etc/group type=file uname=root gname=wheel mode=0644\n'
        f'./boot type=dir uname=root gname=wheel mode=0755\n'
        f'./etc/bsdextension type=dir uname=capability gname=capability mode=0700\n'
        f'./etc/bsdextension/policy type=file uname=capability gname=capability mode=0600\n'
        f'./etc/setuid-helper type=file uname=root gname=wheel mode=04755\n'
        f'./etc/immutable type=file uname=root gname=wheel mode=0444 flags=schg\n'
        f'./tmp type=dir uname=root gname=wheel mode=01777\n')
    base, kinds, modes, flags, users, groups = read_metalog_owners(
        metalog, root / 'etc/master.passwd', root / 'etc/group')
    assert base['etc/bsdextension'] == (uid, gid)
    assert kinds['etc/bsdextension'] == 'dir'
    assert users['capability'] == uid and groups['capability'] == gid
    apply_metalog_ownership(root, base, kinds, modes)
    # This is an intentional builder-generated file absent from METALOG.
    (root / 'etc/fstab').write_text('/dev/vtbd0p2 / ufs rw 1 1\n')
    os.chown(root / 'etc/fstab', uid, gid)
    # Model the builder append after the authoritative base stage is applied.
    (root / 'boot/loader.conf').write_text('builder config\n')
    os.chown(root / 'boot/loader.conf', uid, gid)
    assert os.stat(root / 'etc/setuid-helper').st_mode & 0o7777 == 0o4755
    assert os.stat(root / 'tmp').st_mode & 0o7777 == 0o1777
    bad_accounts = Path(temp) / 'bad-accounts.METALOG'
    bad_accounts.write_text(metalog.read_text() +
                            './unowned type=file uname=missing gname=wheel\n')
    fails(lambda: read_metalog_owners(
        bad_accounts, root / 'etc/master.passwd', root / 'etc/group'),
        'unknown target user missing')

    package = Path(temp) / 'fixture.pkg'
    manifest = {
        'name': 'fixture-1',
        'files': {
            '/usr/local/bin/demo': {'uname': 'capability',
                                     'gname': 'capability', 'perm': '0555'},
            '/usr/local/bin/demo-link': {'uname': 'root', 'gname': 'wheel',
                                          'perm': '0777'},
        },
        'directories': {'/usr/local/bin': {'uname': 'root', 'gname': 'wheel',
                                           'perm': '0755'}},
    }
    manifest_file = Path(temp) / '+MANIFEST'
    manifest_file.write_text(json.dumps(manifest))
    with tarfile.open(package, 'w') as archive:
        archive.add(manifest_file, arcname='+MANIFEST')
        directory = tarfile.TarInfo('/usr/local/bin/')
        directory.type = tarfile.DIRTYPE
        directory.mode = 0o755
        archive.addfile(directory)
        demo = tarfile.TarInfo('/usr/local/bin/demo')
        demo.mode = 0o555
        demo.size = len(b'demo\n')
        archive.addfile(demo, io.BytesIO(b'demo\n'))
        link = tarfile.TarInfo('/usr/local/bin/demo-link')
        link.type = tarfile.SYMTYPE
        link.linkname = 'demo'
        archive.addfile(link)
    (root / 'usr/local/bin').mkdir(parents=True)
    os.chown(root / 'usr/local/bin', uid, gid)
    (root / 'usr/local/bin/demo').write_text('demo\n')
    os.chown(root / 'usr/local/bin/demo', uid, gid)
    (root / 'usr/local/bin/demo').chmod(0o555)
    (root / 'usr/local/bin/demo-link').symlink_to('demo')
    os.lchown(root / 'usr/local/bin/demo-link', uid, gid)
    output = Path(temp) / 'ownership.mtree'
    generated = {'usr', 'usr/local', 'usr/local/bin',
                 'boot/loader.conf', 'etc/fstab'}
    generated_metadata = {'boot/loader.conf': ('file', 0o644),
                          'etc/fstab': ('file', 0o644)}
    write_root_ownership_mtree(root, metalog, root / 'etc/master.passwd',
                               root / 'etc/group', [package],
                               generated, output,
                               generated_metadata=generated_metadata)
    spec = output.read_text()
    assert './etc/bsdextension type=dir uid={} gid={} mode=0700'.format(uid, gid) in spec
    assert './usr/local/bin/demo type=file uid={} gid={}'.format(uid, gid) in spec
    assert './usr/local/bin/demo-link type=link uid={} gid={} link=demo'.format(uid, gid) in spec
    assert './etc/setuid-helper type=file uid={} gid={} mode=4755'.format(uid, gid) in spec
    assert './tmp type=dir uid={} gid={} mode=1777'.format(uid, gid) in spec
    assert './boot/loader.conf type=file uid={} gid={} mode=0644'.format(uid, gid) in spec
    assert './etc/fstab type=file uid={} gid={} mode=0644'.format(uid, gid) in spec
    fails(lambda: write_root_ownership_mtree(
        root, metalog, root / 'etc/master.passwd', root / 'etc/group',
        [package], generated, output),
        'generated path lacks explicit type/mode metadata: boot/loader.conf')
    (root / 'etc/fstab').chmod(0o600)
    fails(lambda: write_root_ownership_mtree(
        root, metalog, root / 'etc/master.passwd', root / 'etc/group',
        [package], generated, output,
        generated_metadata=generated_metadata),
        'image mode disagrees with generated metadata for etc/fstab')
    (root / 'etc/fstab').chmod(0o644)
    assert './etc/immutable type=file uid={} gid={} mode=0444 flags=schg'.format(uid, gid) in spec

    (root / 'usr/local/bin/demo-link').unlink()
    (root / 'usr/local/bin/demo-link').symlink_to('wrong-target')
    fails(lambda: write_root_ownership_mtree(
        root, metalog, root / 'etc/master.passwd', root / 'etc/group',
        [package], generated, output,
        generated_metadata=generated_metadata),
        'image symlink target disagrees with package archive')
    (root / 'usr/local/bin/demo-link').unlink()
    (root / 'usr/local/bin/demo-link').symlink_to('demo')
    os.lchown(root / 'usr/local/bin/demo-link', uid, gid)

    # The image root is covered by the staged METALOG just like every other
    # base directory. A builder-side chmod must not silently override it.
    root.chmod(0o700)
    fails(lambda: write_root_ownership_mtree(
        root, metalog, root / 'etc/master.passwd', root / 'etc/group',
        [package], generated, output,
        generated_metadata=generated_metadata),
        'image root mode disagrees with staged METALOG')
    root.chmod(0o755)

    incomplete_package = Path(temp) / 'incomplete.pkg'
    manifest_file.write_text(json.dumps({
        'name': 'incomplete-1', 'files': {'/usr/local/bin/demo': {'perm': '0555'}},
        'directories': {},
    }))
    subprocess.run(['tar', '-cf', str(incomplete_package), '+MANIFEST'],
                   cwd=temp, check=True)
    fails(lambda: write_root_ownership_mtree(
        root, metalog, root / 'etc/master.passwd', root / 'etc/group',
        [incomplete_package], generated, output,
        generated_metadata=generated_metadata),
        'ownership record lacks uname/uid')

    for account_kind in ('users', 'groups'):
        manifest_file.write_text(json.dumps({
            'name': 'account-creating-1', account_kind: ['unexpected-account'],
            'files': {}, 'directories': {},
        }))
        account_package = Path(temp) / ('account-creating-' + account_kind + '.pkg')
        with tarfile.open(account_package, 'w') as archive:
            archive.add(manifest_file, arcname='+MANIFEST')
        fails(lambda path=account_package, kind=account_kind:
              package_archive_owners([path], users, groups),
              'package-created ' + account_kind + ' are unsupported')

    (root / 'unaccounted').write_text('must fail closed')
    fails(lambda: write_root_ownership_mtree(
        root, metalog, root / 'etc/master.passwd', root / 'etc/group',
        [package], generated, output,
        generated_metadata=generated_metadata), 'no authoritative owner: unaccounted')
    (root / 'unaccounted').unlink()
    bad = Path(temp) / 'bad.METALOG'
    bad.write_text(metalog.read_text() + './missing type=file uname=root gname=wheel mode=0644\n')
    fails(lambda: apply_metalog_ownership(root,
        read_metalog_owners(bad, root / 'etc/master.passwd', root / 'etc/group')[0],
        read_metalog_owners(bad, root / 'etc/master.passwd', root / 'etc/group')[1],
        read_metalog_owners(bad, root / 'etc/master.passwd', root / 'etc/group')[2]),
        'names missing root paths')

with tempfile.TemporaryDirectory(prefix='worker-mtree-parse-') as temp:
    root = Path(temp)
    (root / 'space name').write_text('fixture\n')
    (root / 'link').symlink_to('space name')
    spec = root.parent / (root.name + '.mtree')
    try:
        spec.write_text('\n'.join([
            '. type=dir',
            './' + mtree_quote('space name') + ' type=file',
            './link type=link link=' + mtree_quote('space name'),
            '',
        ]))
        subprocess.run(['mtree', '-f', str(spec), '-p', str(root)], check=True)
    finally:
        spec.unlink(missing_ok=True)

with tempfile.TemporaryDirectory(prefix='worker-stage-copy-') as temp:
    source = Path(temp) / 'stage'
    target = Path(temp) / 'root'
    (source / 'etc').mkdir(parents=True)
    (source / 'etc/config').write_text('target file\n')
    (source / 'runtime.plist').write_text('package stage metadata\n')
    owners = {'.': (os.getuid(), os.getgid()),
              'etc': (os.getuid(), os.getgid()),
              'etc/config': (os.getuid(), os.getgid())}
    modes = {'.': 0o755, 'etc': 0o755, 'etc/config': 0o644}
    copy_staged_root(source, target, owners, modes, shutil.copyfile)
    assert (target / 'etc/config').read_text() == 'target file\n'
    assert not (target / 'runtime.plist').exists()
    (source / 'unexpected').write_text('must fail closed\n')
    fails(lambda: copy_staged_root(source, Path(temp) / 'rejected', owners, modes,
                                   shutil.copyfile),
          'unclassified path outside staged METALOG: unexpected')

with tempfile.TemporaryDirectory(prefix='worker-generated-hardlink-') as temp:
    root = Path(temp) / 'root'
    (root / 'etc').mkdir(parents=True)
    (root / 'rescue').mkdir()
    uid, gid = os.getuid(), os.getgid()
    os.chown(root / 'etc', uid, gid)
    os.chown(root / 'rescue', uid, gid)
    (root / 'etc/master.passwd').write_text(
        f'root:*:{uid}:{gid}::0:0:root:/root:/bin/sh\n')
    (root / 'etc/master.passwd').chmod(0o600)
    (root / 'etc/group').write_text(f'wheel:*:{gid}:root\n')
    (root / 'rescue/rescue').write_text('rescue binary\n')
    os.chown(root / 'rescue/rescue', uid, gid)
    (root / 'rescue/rescue').chmod(0o555)
    os.link(root / 'rescue/rescue', root / 'rescue/hostname')
    metalog = root / 'METALOG'
    metalog.write_text(
        f'. type=dir uname=root gname=wheel mode=0755\n'
        f'./etc type=dir uname=root gname=wheel mode=0755\n'
        f'./etc/master.passwd type=file uname=root gname=wheel mode=0600\n'
        f'./etc/group type=file uname=root gname=wheel mode=0644\n'
        f'./rescue type=dir uname=root gname=wheel mode=0755\n'
        f'./rescue/rescue type=file uname=root gname=wheel mode=0555\n')
    generated = {'rescue/hostname'}
    output = Path(temp) / 'ownership.mtree'
    write_root_ownership_mtree(
        root, metalog, root / 'etc/master.passwd', root / 'etc/group', [],
        generated, output, generated_hardlinks={'rescue/hostname': 'rescue/rescue'})
    assert './rescue/hostname type=file uid={} gid={} mode=0555'.format(uid, gid) in output.read_text()
    (root / 'rescue/hostname').unlink()
    (root / 'rescue/hostname').write_text('not a hardlink\n')
    (root / 'rescue/hostname').chmod(0o555)
    fails(lambda: write_root_ownership_mtree(
        root, metalog, root / 'etc/master.passwd', root / 'etc/group', [],
        generated, output, generated_hardlinks={'rescue/hostname': 'rescue/rescue'}),
        'generated path is not the declared hard link')

print('worker mtree ownership and escaping: PASS')
