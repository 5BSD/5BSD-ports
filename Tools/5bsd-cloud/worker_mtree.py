"""Helpers for generating makefs-compatible mtree specifications."""

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile


def mtree_quote(value):
    """Escape a filesystem byte string for an mtree pathname or link value."""
    raw = value if isinstance(value, bytes) else value.encode('utf-8', 'surrogateescape')
    return ''.join(chr(byte) if 0x21 <= byte <= 0x7e and byte not in (0x23, 0x5c)
                   else '\\' + format(byte, '03o') for byte in raw)


def parse_root_size_gib(value):
    """Accept only a bounded integer image size to keep makefs predictable."""
    if not re.fullmatch(r'[0-9]+', str(value)):
        raise ValueError('root image size must be an integer from 6 through 64 GiB')
    size = int(value, 10)
    if not 6 <= size <= 64:
        raise ValueError('root image size must be an integer from 6 through 64 GiB')
    return size


def worker_generated_ownership():
    """Return paths and explicit metadata for builder-created worker paths."""
    paths = {
        'root/.ssh', 'root/.ssh/authorized_keys',
        'etc/ssh/ssh_host_ed25519_key', 'etc/ssh/ssh_host_ed25519_key.pub',
        'boot/loader.conf', 'tests/guest-oci-smoke.sh', 'etc/fstab',
        'etc/resolv.conf', 'etc/rc.conf',
        'usr/local/etc/containers/policy.json',
        'usr/local/etc/containers/storage.conf',
        'usr/local/etc/containers/registries.conf',
        'usr/local/etc/crio/crio.conf', 'usr/local/etc/crictl.yaml',
        'tests/5bsd-cloud-disposable',
    }
    rescue_names = ('hostname', 'ifconfig', 'route', 'ps', 'kill',
                    'rm', 'chmod', 'chown', 'tar')
    hardlinks = {'rescue/' + name: 'rescue/rescue' for name in rescue_names}
    paths.update(hardlinks)
    paths.update({
        'var/tmp', 'tmp', 'usr/local/etc/crio', 'usr/local/etc/containers',
        'usr/local/etc/cni', 'usr/local/etc/cni/net.d', 'root/.ssh', 'var/log',
        'var/empty', 'var/db', 'var/db/crio', 'var/run', 'usr/local/etc/kubernetes',
        'var/lib', 'var/lib/kubelet', 'tests',
        'usr/local/etc/kubernetes/manifests',
    })
    metadata = {
        'root/.ssh': ('dir', 0o700),
        'root/.ssh/authorized_keys': ('file', 0o600),
        'etc/ssh/ssh_host_ed25519_key': ('file', 0o600),
        'etc/ssh/ssh_host_ed25519_key.pub': ('file', 0o644),
        'boot/loader.conf': ('file', 0o644),
        'tests/guest-oci-smoke.sh': ('file', 0o644),
        'etc/fstab': ('file', 0o644),
        'etc/resolv.conf': ('file', 0o644),
        'etc/rc.conf': ('file', 0o644),
        'usr/local/etc/containers/policy.json': ('file', 0o644),
        'usr/local/etc/containers/storage.conf': ('file', 0o644),
        'usr/local/etc/containers/registries.conf': ('file', 0o644),
        'usr/local/etc/crio/crio.conf': ('file', 0o644),
        'usr/local/etc/crictl.yaml': ('file', 0o644),
        'tests/5bsd-cloud-disposable': ('file', 0o644),
        'var/tmp': ('dir', 0o1777), 'tmp': ('dir', 0o1777),
        'usr/local/etc/crio': ('dir', 0o755),
        'usr/local/etc/containers': ('dir', 0o755),
        'usr/local/etc/cni': ('dir', 0o755),
        'usr/local/etc/cni/net.d': ('dir', 0o755),
        'var/log': ('dir', 0o755), 'var/empty': ('dir', 0o755),
        'var/db': ('dir', 0o755), 'var/db/crio': ('dir', 0o755),
        'var/run': ('dir', 0o755),
        'usr/local/etc/kubernetes': ('dir', 0o755),
        'usr/local/etc/kubernetes/manifests': ('dir', 0o755),
        'var/lib': ('dir', 0o755), 'var/lib/kubelet': ('dir', 0o755),
        'tests': ('dir', 0o755),
    }
    return paths, metadata, hardlinks


def ensure_generated_directories(root, generated_metadata):
    """Create only missing generated directories with their declared modes.

    Existing staged or package-owned directories retain their authoritative
    metadata and are checked by write_root_ownership_mtree later.
    """
    root = Path(root)
    directories = sorted(
        ((name, mode) for name, (kind, mode) in generated_metadata.items()
         if kind == 'dir'), key=lambda item: (item[0].count('/'), item[0]))
    declared = {name for name, _ in directories}
    for name, mode in directories:
        target = root / name
        if target.is_symlink():
            raise ValueError('generated directory is a symlink: ' + name)
        if target.exists():
            if not target.is_dir():
                raise ValueError('generated directory is not a directory: ' + name)
            continue
        parent = target.parent
        parent_name = parent.relative_to(root).as_posix()
        if parent != root and not parent.exists() and parent_name not in declared:
            raise ValueError('generated directory parent is not classified: ' + name)
        target.mkdir(mode=mode)
        target.chmod(mode)


def write_generated_file(path, content, mode=0o644):
    """Write a generated regular file with a mode independent of umask."""
    if not isinstance(mode, int) or mode < 0 or mode > 0o7777:
        raise ValueError('invalid generated file mode')
    path = Path(path)
    path.write_text(content)
    path.chmod(mode)


def set_generated_mode(path, mode):
    """Set and verify the declared mode of a file created by an external tool."""
    if not isinstance(mode, int) or mode < 0 or mode > 0o7777:
        raise ValueError('invalid generated file mode')
    path = Path(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('generated mode target is not a regular file: ' + str(path))
    path.chmod(mode)


def append_generated_file(path, content, mode=0o644):
    """Append generated text and set its declared mode even when created."""
    if not isinstance(mode, int) or mode < 0 or mode > 0o7777:
        raise ValueError('invalid generated file mode')
    path = Path(path)
    with path.open('a') as stream:
        stream.write(content)
    path.chmod(mode)


def set_worker_root_shell(passwd_path):
    """Set root's login shell after pkg installs have finished merging passwd."""
    passwd_path = Path(passwd_path)
    rows = passwd_path.read_text().splitlines()
    roots = [index for index, line in enumerate(rows) if line.startswith('root:')]
    if len(roots) != 1:
        raise ValueError('target master.passwd must contain exactly one root account')
    fields = rows[roots[0]].split(':')
    if len(fields) != 10:
        raise ValueError('target root master.passwd entry must have ten fields')
    fields[9] = '/bin/sh'
    rows[roots[0]] = ':'.join(fields)
    passwd_path.write_text('\n'.join(rows) + '\n')
    passwd_path.chmod(0o600)


def is_stage_build_artifact(relative):
    """Recognize known package-stage outputs that are not root filesystem data."""
    parts = relative.split('/')
    name = parts[-1]
    if len(parts) == 1:
        return (name == 'meta' or name.endswith('.plist') or
                (name.startswith('set-') and name.endswith('.ucl')))
    if parts[0] == 'boot' and len(parts) == 3 and parts[1] == 'kernel':
        return name.endswith('.ko')
    if (relative in ('usr/lib/debug', 'usr/lib/debug/boot',
                     'usr/lib/debug/boot/kernel') or
            parts[:4] == ['usr', 'lib', 'debug', 'boot'] and
            len(parts) == 6 and parts[4] == 'kernel'):
        return name.endswith('.ko.debug')
    return (relative == 'usr/tests/sys/mac_capability/fixtures' or
            relative.startswith('usr/tests/sys/mac_capability/fixtures/') or
            relative == 'usr/lib/debug/usr/tests/sys/mac_capability/fixtures' or
            relative.startswith('usr/lib/debug/usr/tests/sys/mac_capability/fixtures/'))


def copy_staged_root(source, destination, owners, modes, copy_file):
    """Copy only METALOG-owned paths; skip known stage artifacts, reject others."""
    source = Path(source).resolve(strict=True)
    destination = Path(destination)
    destination.mkdir(mode=0o700, parents=True)

    def descend(src, dst, relative=''):
        for entry in os.scandir(src):
            name = entry.name
            if relative:
                child = relative + '/' + name
            else:
                child = name
            if child == 'METALOG':
                continue
            if child not in owners:
                if is_stage_build_artifact(child):
                    continue
                raise ValueError('unclassified path outside staged METALOG: ' + child)
            target = dst / name
            if entry.is_symlink():
                os.symlink(os.readlink(entry.path), target)
            elif entry.is_dir(follow_symlinks=False):
                target.mkdir(mode=0o700)
                descend(Path(entry.path), target, child)
                os.chmod(target, modes[child])
            elif entry.is_file(follow_symlinks=False):
                copy_file(entry.path, target)
            else:
                raise ValueError('unsupported source-stage object: ' + child)

    descend(source, destination)
    os.chmod(destination, modes['.'])


def _mtree_fields(line):
    """Split one METALOG record, decoding mtree octal escapes."""
    fields = []
    field = bytearray()
    i = 0
    while i < len(line):
        byte = line[i]
        if byte in b' \t\r\n':
            if field:
                fields.append(os.fsdecode(bytes(field)))
                field.clear()
            i += 1
            continue
        if byte == ord('\\'):
            if i + 3 < len(line) and all(c in b'01234567' for c in line[i + 1:i + 4]):
                field.append(int(line[i + 1:i + 4], 8))
                i += 4
                continue
            if i + 1 >= len(line):
                raise ValueError('trailing escape in METALOG record')
            field.append(line[i + 1])
            i += 2
            continue
        field.append(byte)
        i += 1
    if field:
        fields.append(os.fsdecode(bytes(field)))
    return fields


def _target_accounts(passwd_path, group_path):
    users, groups = {}, {}
    for line in Path(passwd_path).read_text().splitlines():
        if not line or line.startswith('#'):
            continue
        fields = line.split(':')
        if len(fields) < 4:
            raise ValueError('malformed target master.passwd entry')
        name = fields[0]
        try:
            uid = int(fields[2], 10)
        except ValueError as error:
            raise ValueError('invalid UID in target master.passwd') from error
        if name in users and users[name] != uid:
            raise ValueError('conflicting target passwd name: ' + name)
        users[name] = uid
    for line in Path(group_path).read_text().splitlines():
        if not line or line.startswith('#'):
            continue
        fields = line.split(':')
        if len(fields) < 3:
            raise ValueError('malformed target group entry')
        name = fields[0]
        try:
            gid = int(fields[2], 10)
        except ValueError as error:
            raise ValueError('invalid GID in target group') from error
        if name in groups and groups[name] != gid:
            raise ValueError('conflicting target group name: ' + name)
        groups[name] = gid
    return users, groups


def _normal_path(value):
    if value == '.' or value == './':
        return '.'
    if value.startswith('/'):
        raise ValueError('absolute path in staged METALOG')
    value = value[2:] if value.startswith('./') else value
    parts = value.split('/')
    if not value or any(part in ('', '.', '..') for part in parts):
        raise ValueError('unsafe path in staged METALOG: ' + value)
    return '/'.join(parts)


def _record_owner(fields, users, groups, *, source):
    if 'uname' in fields:
        try:
            uid = users[fields['uname']]
        except KeyError as error:
            raise ValueError(f'{source}: unknown target user {fields["uname"]}') from error
        if 'uid' in fields and int(fields['uid'], 10) != uid:
            raise ValueError(f'{source}: uname and uid disagree')
    elif 'uid' in fields:
        uid = int(fields['uid'], 10)
    else:
        raise ValueError(f'{source}: ownership record lacks uname/uid')
    if 'gname' in fields:
        try:
            gid = groups[fields['gname']]
        except KeyError as error:
            raise ValueError(f'{source}: unknown target group {fields["gname"]}') from error
        if 'gid' in fields and int(fields['gid'], 10) != gid:
            raise ValueError(f'{source}: gname and gid disagree')
    elif 'gid' in fields:
        gid = int(fields['gid'], 10)
    else:
        raise ValueError(f'{source}: ownership record lacks gname/gid')
    if uid < 0 or gid < 0:
        raise ValueError(f'{source}: negative UID or GID')
    return uid, gid


def _record_mode(fields, *, source):
    value = fields.get('mode', fields.get('perm'))
    if value is None:
        raise ValueError(f'{source}: ownership record lacks mode/perm')
    try:
        mode = int(value, 8)
    except ValueError as error:
        raise ValueError(f'{source}: invalid mode/perm') from error
    if mode < 0 or mode > 0o7777:
        raise ValueError(f'{source}: mode/perm outside 0000..7777')
    return mode


def read_metalog_owners(metalog, passwd_path, group_path):
    """Read complete target ownership metadata from the staged base METALOG."""
    users, groups = _target_accounts(passwd_path, group_path)
    owners, kinds, modes, flags = {}, {}, {}, {}
    path = Path(metalog)
    for number, raw in enumerate(path.read_bytes().splitlines(), 1):
        fields = _mtree_fields(raw)
        if not fields or fields[0].startswith('#'):
            continue
        name = _normal_path(fields[0])
        attrs = {}
        for item in fields[1:]:
            if '=' not in item:
                raise ValueError(f'{path}:{number}: malformed METALOG attribute')
            key, value = item.split('=', 1)
            if key in attrs and attrs[key] != value:
                raise ValueError(f'{path}:{number}: conflicting duplicate attribute {key}')
            attrs[key] = value
        owner = _record_owner(attrs, users, groups, source=f'{path}:{number}')
        mode = _record_mode(attrs, source=f'{path}:{number}')
        flag = attrs.get('flags', '')
        kind = attrs.get('type')
        if kind not in ('dir', 'file', 'link', 'block', 'char', 'fifo', 'socket'):
            raise ValueError(f'{path}:{number}: missing or unsupported entry type')
        if name in owners and (owners[name] != owner or kinds[name] != kind or
                               modes[name] != mode or flags[name] != flag):
            raise ValueError(f'{path}:{number}: conflicting METALOG ownership/type for {name}')
        owners[name] = owner
        kinds[name] = kind
        modes[name] = mode
        flags[name] = flag
    if '.' not in owners or kinds['.'] != 'dir':
        raise ValueError('staged METALOG lacks the root directory ownership record')
    return owners, kinds, modes, flags, users, groups


def package_archive_owners(archives, users, groups):
    """Read per-file/per-directory ownership from pinned package manifests."""
    owners, kinds, modes, flags, links = {}, {}, {}, {}, {}
    for archive in archives:
        try:
            manifest = json.loads(subprocess.check_output(
                ['tar', '-xOf', str(archive), '+MANIFEST'], text=True))
        except (subprocess.CalledProcessError, json.JSONDecodeError) as error:
            raise ValueError('unreadable package ownership manifest: ' + str(archive)) from error
        if not isinstance(manifest, dict) or not isinstance(manifest.get('name'), str):
            raise ValueError('package manifest lacks a package name: ' + str(archive))
        for account_kind in ('users', 'groups'):
            accounts = manifest.get(account_kind, [])
            if accounts not in (None, [], {}):
                raise ValueError(f'{manifest["name"]}: package-created {account_kind} are unsupported')
        payload_kinds = {}
        try:
            with Path(archive).open('rb') as probe:
                zstd_compressed = probe.read(4) == b'\x28\xb5\x2f\xfd'
            if zstd_compressed:
                decoder = subprocess.Popen(['zstd', '-dc', str(archive)],
                                           stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE)
                package_stream = tarfile.open(fileobj=decoder.stdout, mode='r|')
            else:
                decoder = None
                package_stream = tarfile.open(archive, 'r:*')
            with package_stream as package:
                for member in package:
                    if member.name in ('+MANIFEST', '+COMPACT_MANIFEST') or member.name.startswith('+'):
                        continue
                    raw_name = member.name.rstrip('/')
                    if raw_name.startswith('/'):
                        raw_name = raw_name[1:]
                    name = _normal_path(raw_name)
                    if member.isdir():
                        kind = 'dir'
                    elif member.issym():
                        kind = 'link'
                    elif member.isreg():
                        kind = 'file'
                    else:
                        raise ValueError(f'{manifest["name"]}: unsupported package payload type for {name}')
                    if name in payload_kinds and payload_kinds[name] != kind:
                        raise ValueError(f'{manifest["name"]}: conflicting payload types for {name}')
                    payload_kinds[name] = kind
                    if kind == 'link':
                        links[name] = member.linkname
            if decoder is not None:
                decoder.stdout.close()
                stderr = decoder.stderr.read()
                if decoder.wait() != 0:
                    raise ValueError('zstd could not decode package: ' + str(archive) +
                                     ': ' + stderr.decode('utf-8', 'replace'))
        except (OSError, tarfile.TarError) as error:
            raise ValueError('unreadable package payload: ' + str(archive)) from error
        for key, kind in (('files', 'file'), ('directories', 'dir')):
            # pkg omits empty sections in some real archives (for example,
            # expat has no package-owned directories).
            records = manifest.get(key, {})
            if not isinstance(records, dict):
                raise ValueError(f'{manifest["name"]}: package manifest lacks {key}')
            for raw_name, attrs in records.items():
                if not isinstance(raw_name, str) or not raw_name.startswith('/'):
                    raise ValueError(f'{manifest["name"]}: invalid package path')
                name = _normal_path(raw_name[1:])
                if not isinstance(attrs, dict):
                    raise ValueError(f'{manifest["name"]}: invalid ownership record for {raw_name}')
                owner = _record_owner(attrs, users, groups,
                                      source=f'{manifest["name"]}:{raw_name}')
                mode = _record_mode(attrs, source=f'{manifest["name"]}:{raw_name}')
                flag = attrs.get('fflags', attrs.get('flags', ''))
                payload_kind = payload_kinds.get(name)
                if payload_kind is not None and payload_kind != kind and not (
                        key == 'files' and payload_kind == 'link'):
                    raise ValueError(f'{manifest["name"]}: payload type disagrees for {raw_name}')
                actual_kind = payload_kind or kind
                if name in owners and (owners[name] != owner or kinds[name] != actual_kind or
                                       modes[name] != mode or flags[name] != flag):
                    raise ValueError(f'package manifests disagree on ownership/type for {raw_name}')
                owners[name] = owner
                kinds[name] = actual_kind
                modes[name] = mode
                flags[name] = flag
        described = set()
        for key in ('files', 'directories'):
            described.update(_normal_path(raw[1:]) for raw in manifest.get(key, {}))
        missing_records = sorted(set(payload_kinds) - described)
        if missing_records:
            raise ValueError(f'{manifest["name"]}: package payload lacks ownership metadata for ' +
                             ', '.join(missing_records[:8]))
        absent_payload = sorted(described - set(payload_kinds))
        if absent_payload:
            raise ValueError(f'{manifest["name"]}: package metadata names absent payload paths: ' +
                             ', '.join(absent_payload[:8]))
    return owners, kinds, modes, flags, links


def _root_entries(root):
    root = Path(root).resolve(strict=True)
    entries = {'.': root}
    for path in root.rglob('*'):
        entries[path.relative_to(root).as_posix()] = path
    return entries


def apply_metalog_ownership(root, owners, kinds, modes):
    """Apply staged base ownership to the copied root before pkg overlays."""
    root = Path(root).resolve(strict=True)
    entries = _root_entries(root)
    missing = sorted(set(owners) - entries.keys())
    # METALOG describes the stage itself.  Exclude its own metadata file if
    # absent from the source list; all other missing entries are a corrupt copy.
    missing = [name for name in missing if name != 'METALOG']
    if missing:
        raise ValueError('staged METALOG names missing root paths: ' + ', '.join(missing[:8]))
    unrecorded = sorted(set(entries) - set(owners) - {'METALOG'})
    if unrecorded:
        raise ValueError('staged root has paths absent from METALOG: ' + ', '.join(unrecorded[:8]))
    for name, (uid, gid) in owners.items():
        target = root if name == '.' else root / name
        info = target.lstat()
        actual_kind = ('dir' if stat.S_ISDIR(info.st_mode) else
                       'file' if stat.S_ISREG(info.st_mode) else
                       'link' if stat.S_ISLNK(info.st_mode) else
                       'char' if stat.S_ISCHR(info.st_mode) else
                       'block' if stat.S_ISBLK(info.st_mode) else
                       'fifo' if stat.S_ISFIFO(info.st_mode) else
                       'socket' if stat.S_ISSOCK(info.st_mode) else 'unknown')
        if actual_kind != kinds[name]:
            raise ValueError(f'staged METALOG type mismatch for {name}: {actual_kind}')
        if stat.S_ISLNK(info.st_mode):
            os.lchown(target, uid, gid)
        else:
            os.chown(target, uid, gid)
            os.chmod(target, modes[name])


def write_root_ownership_mtree(root, metalog, passwd_path, group_path,
                               package_archives, generated_paths, output,
                               *, package_database=('var/db/pkg',
                                                    'var/tmp/worker-pkg-repos'),
                               generated_metadata=None,
                               generated_hardlinks=None):
    """Write a complete ownership-preserving makefs spec or fail closed.

    Base paths are sourced from the staged METALOG. Worker package paths are
    sourced from their hash-pinned +MANIFEST metadata. Builder-created paths
    must be named explicitly in generated_paths and, when not already described
    by base/package metadata, have an explicit generated_metadata (kind, mode)
    record. Generated hard links may inherit metadata only from a verified
    source/package-owned target. Package database/config paths are attributed
    to pkg itself and must be root:wheel on disk.
    """
    root = Path(root).resolve(strict=True)
    base, base_kinds, base_modes, base_flags, users, groups = read_metalog_owners(
        metalog, passwd_path, group_path)
    packages, package_kinds, package_modes, package_flags, package_links = package_archive_owners(
        package_archives, users, groups)
    # pkg can create an unlisted parent directory while extracting an
    # explicitly manifested payload. Only those strict ancestors qualify.
    package_parents = set()
    for name in packages:
        parent = Path(name).parent
        while str(parent) != '.':
            package_parents.add(parent.as_posix())
            parent = parent.parent
    expected, kinds = dict(base), dict(base_kinds)
    modes, flags = dict(base_modes), dict(base_flags)
    for name, owner in packages.items():
        if name in expected and (expected[name] != owner or kinds[name] != package_kinds[name] or
                                 modes[name] != package_modes[name] or
                                 flags[name] != package_flags[name]):
            raise ValueError('staged METALOG and package manifest disagree for ' + name)
        expected[name] = owner
        kinds[name] = package_kinds[name]
        modes[name] = package_modes[name]
        flags[name] = package_flags[name]
    generated = {_normal_path(name) for name in generated_paths}
    generated_metadata = generated_metadata or {}
    generated_hardlinks = generated_hardlinks or {}
    normalized_metadata = {}
    for name, value in generated_metadata.items():
        normalized = _normal_path(name)
        if normalized in normalized_metadata:
            raise ValueError('duplicate normalized generated metadata path: ' + normalized)
        normalized_metadata[normalized] = value
    normalized_hardlinks = {}
    for name, target in generated_hardlinks.items():
        normalized = _normal_path(name)
        if normalized in normalized_hardlinks:
            raise ValueError('duplicate normalized generated hard link: ' + normalized)
        normalized_hardlinks[normalized] = _normal_path(target)
    generated_metadata, generated_hardlinks = normalized_metadata, normalized_hardlinks
    if not set(generated_metadata).issubset(generated):
        raise ValueError('generated metadata names an unclassified path')
    if not set(generated_hardlinks).issubset(generated):
        raise ValueError('generated hard links name an unclassified path')
    root_uid = users.get('root')
    wheel_gid = groups.get('wheel')
    if root_uid is None or wheel_gid is None:
        raise ValueError('target root:wheel identity is missing')
    entries = _root_entries(root)
    if stat.S_IMODE(entries['.'].lstat().st_mode) != modes['.']:
        raise ValueError('image root mode disagrees with staged METALOG')
    output_lines = ['. type=dir uid={} gid={} mode={:04o}'.format(
        expected['.'][0], expected['.'][1], modes['.'])]
    missing = sorted((set(expected) - entries.keys()) - {'METALOG'})
    if missing:
        raise ValueError('ownership metadata names missing image paths: ' + ', '.join(missing[:8]))
    for name, path in sorted(entries.items()):
        if name in ('.', 'METALOG'):
            continue
        info = path.lstat()
        generated_record = False
        if name in expected:
            uid, gid = expected[name]
            expected_kind = kinds[name]
        elif name in package_parents:
            if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o755:
                raise ValueError('implicit package parent must be a 0755 directory: ' + name)
            uid, gid = root_uid, wheel_gid
            expected_kind = 'dir'
            modes[name] = 0o755
        elif name in generated:
            generated_record = True
            if name in generated_hardlinks:
                target_name = _normal_path(generated_hardlinks[name])
                if target_name not in expected:
                    raise ValueError('generated hard link target lacks authoritative metadata: ' +
                                     target_name)
                target = root / target_name
                if not target.exists() or not os.path.samefile(path, target):
                    raise ValueError('generated path is not the declared hard link: ' + name)
                uid, gid = expected[target_name]
                expected_kind, required_mode = 'file', modes[target_name]
                if target_name in flags:
                    flags[name] = flags[target_name]
            elif name in generated_metadata:
                expected_kind, required_mode = generated_metadata[name]
                if expected_kind not in ('dir', 'file') or not isinstance(required_mode, int):
                    raise ValueError('invalid generated metadata for ' + name)
                uid, gid = root_uid, wheel_gid
            else:
                raise ValueError('generated path lacks explicit type/mode metadata: ' + name)
        elif any(name == prefix or name.startswith(prefix + '/')
                 for prefix in package_database):
            uid, gid = root_uid, wheel_gid
            expected_kind = None
        else:
            raise ValueError('image path has no authoritative owner: ' + name)
        if (info.st_uid, info.st_gid) != (uid, gid):
            raise ValueError('image owner disagrees with source metadata for ' + name)
        if stat.S_ISDIR(info.st_mode):
            kind = 'dir'
        elif stat.S_ISREG(info.st_mode):
            kind = 'file'
        elif stat.S_ISLNK(info.st_mode):
            kind = 'link'
        else:
            raise ValueError('unsupported special file in worker root: ' + name)
        if expected_kind is not None and kind != expected_kind:
            raise ValueError('image type disagrees with owner metadata for ' + name)
        record = './' + mtree_quote(name) + ' type=' + kind
        if kind == 'link':
            if name in package_links and os.readlink(path) != package_links[name]:
                raise ValueError('image symlink target disagrees with package archive for ' + name)
            record += ' uid={} gid={} link={}'.format(uid, gid,
                                                       mtree_quote(os.readlink(path)))
        else:
            record += ' uid={} gid={} mode={:04o}'.format(
                uid, gid, stat.S_IMODE(info.st_mode))
        if generated_record:
            if kind != 'link' and stat.S_IMODE(info.st_mode) != required_mode:
                raise ValueError('image mode disagrees with generated metadata for ' + name)
        elif expected_kind is not None and kind != 'link' and stat.S_IMODE(info.st_mode) != modes[name]:
            raise ValueError('image mode disagrees with source metadata for ' + name)
        if flags.get(name):
            record += ' flags=' + flags[name]
        output_lines.append(record)
    Path(output).write_text('\n'.join(output_lines) + '\n')
