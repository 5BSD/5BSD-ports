#!/usr/bin/env python3.12
"""Host-enumerated, receipt-bound stage snapshots for disposable worker guests.

9P directory enumeration can omit entries. Snapshot the host UFS stage into a
tar archive and canonical manifest, transfer it over strict SSH, then extract
and verify the guest copy before using it as a builder source root.
"""
import argparse
import ast
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shlex
import stat
import subprocess
import tarfile


def sha_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def declared_builder_inputs(source_root):
    """Read the builder's explicit dependency closure without importing it."""
    source_root = Path(source_root)
    script = source_root / 'build-worker.py'
    if script.is_symlink() or not script.is_file():
        raise ValueError('builder source must contain a regular build-worker.py')
    tree = ast.parse(script.read_text())
    values = [node.value for node in tree.body
              if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == 'BUILDER_INPUTS'
                      for target in node.targets)]
    if len(values) != 1 or not isinstance(values[0], (ast.Tuple, ast.List)):
        raise ValueError('build-worker.py must declare one literal BUILDER_INPUTS sequence')
    names = []
    for value in values[0].elts:
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            raise ValueError('BUILDER_INPUTS must contain only literal filenames')
        name = value.value
        if (not name or Path(name).name != name or name in ('.', '..')
                or '/' in name or '\\' in name):
            raise ValueError('unsafe builder input name: ' + name)
        names.append(name)
    if len(names) != len(set(names)) or 'build-worker.py' not in names:
        raise ValueError('BUILDER_INPUTS has duplicate names or omits build-worker.py')
    return names


def builder_records(source_root, names):
    source_root = Path(source_root)
    records = []
    for name in names:
        path = source_root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('builder input must be a regular file: ' + name)
        info = path.stat()
        records.append({'name': name, 'size': info.st_size,
                        'mode': stat.S_IMODE(info.st_mode),
                        'sha256': sha_file(path)})
    return records


def builder_manifest_digest(inputs, records):
    body = {'inputs': inputs, 'records': records}
    return hashlib.sha256(json.dumps(body, sort_keys=True,
        separators=(',', ':')).encode()).hexdigest()


def validate_builder_manifest(manifest):
    if manifest.get('schema') != 1:
        raise ValueError('unsupported builder-input manifest schema')
    inputs, records = manifest.get('inputs'), manifest.get('records')
    if (not isinstance(inputs, list) or not isinstance(records, list)
            or not inputs or len(inputs) != len(set(inputs))
            or [x.get('name') for x in records if isinstance(x, dict)] != inputs
            or len(records) != len(inputs)):
        raise ValueError('builder-input manifest names and records disagree')
    for record in records:
        name = record.get('name')
        if (not isinstance(name, str) or Path(name).name != name
                or name in ('', '.', '..') or '/' in name or '\\' in name
                or not isinstance(record.get('size'), int) or record['size'] < 0
                or not isinstance(record.get('mode'), int)
                or not 0 <= record['mode'] <= 0o7777
                or not isinstance(record.get('sha256'), str)
                or len(record['sha256']) != 64):
            raise ValueError('invalid builder-input record')
    if 'build-worker.py' not in inputs:
        raise ValueError('builder-input manifest omits build-worker.py')
    if manifest.get('inputs_sha256') != builder_manifest_digest(inputs, records):
        raise ValueError('builder-input manifest digest mismatch')


def create_builder(args):
    source = Path(args.source_root).resolve(strict=True)
    inputs = declared_builder_inputs(source)
    records = builder_records(source, inputs)
    archive_path, manifest_path = Path(args.archive), Path(args.manifest)
    if archive_path.exists() or manifest_path.exists():
        raise ValueError('refusing to overwrite builder-input snapshot output')
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, 'w:') as archive:
        for record in records:
            path = source / record['name']
            info = archive.gettarinfo(str(path), arcname=record['name'])
            if not info.isfile():
                raise ValueError('builder archive member is not regular: ' + record['name'])
            with path.open('rb') as stream:
                archive.addfile(info, stream)
    if builder_records(source, inputs) != records:
        archive_path.unlink(missing_ok=True)
        raise ValueError('builder inputs changed while snapshot archive was created')
    manifest = {'schema': 1, 'inputs': inputs, 'records': records,
                'inputs_sha256': builder_manifest_digest(inputs, records),
                'archive_sha256': sha_file(archive_path),
                'archive_bytes': archive_path.stat().st_size}
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
    print(json.dumps({'result': 'BUILDER_INPUTS_READY', 'entries': len(inputs),
                      'inputs_sha256': manifest['inputs_sha256'],
                      'archive_sha256': manifest['archive_sha256']}))


def extract_builder(args):
    archive_path, manifest_path = Path(args.archive), Path(args.manifest)
    manifest = json.loads(manifest_path.read_text())
    validate_builder_manifest(manifest)
    if args.expected_inputs_sha256 != manifest['inputs_sha256']:
        raise ValueError('builder-input digest differs from host-pinned digest')
    if (sha_file(archive_path) != manifest.get('archive_sha256')
            or archive_path.stat().st_size != manifest.get('archive_bytes')):
        raise ValueError('builder-input archive hash or size mismatch')
    expected = {item['name']: item for item in manifest['records']}
    payloads = {}
    with tarfile.open(archive_path, 'r:') as archive:
        seen = set()
        for member in archive:
            name = member.name.removeprefix('./')
            if (name not in expected or name in seen or not member.isfile()
                    or Path(name).name != name):
                raise ValueError('unsafe, duplicate, or unexpected builder archive member')
            record = expected[name]
            if (member.size != record['size']
                    or member.mode & 0o7777 != record['mode']):
                raise ValueError('builder archive metadata mismatch: ' + name)
            stream = archive.extractfile(member)
            data = stream.read()
            if hashlib.sha256(data).hexdigest() != record['sha256']:
                raise ValueError('builder archive content mismatch: ' + name)
            payloads[name] = data
            seen.add(name)
    if seen != set(expected):
        raise ValueError('builder archive is missing declared inputs')
    parsed_inputs = declared_builder_inputs_from_bytes(payloads['build-worker.py'])
    if parsed_inputs != manifest['inputs']:
        raise ValueError('builder closure disagrees with bundled build-worker.py')
    destination = Path(args.destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError('refusing to overwrite builder destination')
    destination.mkdir(mode=0o700, parents=False)
    for record in manifest['records']:
        path = destination / record['name']
        with path.open('xb') as stream:
            stream.write(payloads[record['name']])
        path.chmod(record['mode'])
    if builder_records(destination, manifest['inputs']) != manifest['records']:
        raise ValueError('extracted builder closure failed hash verification')
    print(json.dumps({'result': 'BUILDER_INPUTS_VERIFIED',
                      'entries': len(manifest['inputs']),
                      'inputs_sha256': manifest['inputs_sha256'],
                      'destination': str(destination.resolve())}))


def declared_builder_inputs_from_bytes(data):
    tree = ast.parse(data.decode('utf-8'))
    values = [node.value for node in tree.body
              if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == 'BUILDER_INPUTS'
                      for target in node.targets)]
    if len(values) != 1 or not isinstance(values[0], (ast.Tuple, ast.List)):
        raise ValueError('bundled build-worker.py has no literal BUILDER_INPUTS')
    return [value.value for value in values[0].elts
            if isinstance(value, ast.Constant) and isinstance(value.value, str)]


def inventory(root):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError('stage root is not a directory')
    records, attributes = [], []
    for parent, dirs, files in os.walk(root, topdown=True, followlinks=False):
        dirs.sort(key=os.fsencode)
        files.sort(key=os.fsencode)
        names = list(dirs) + list(files)
        for name in names:
            path = Path(parent) / name
            rel = os.fsencode(path.relative_to(root))
            if b'\n' in rel or b'\r' in rel or rel.startswith(b'/'):
                raise ValueError('stage path cannot be represented safely in tar input')
            info = path.lstat()
            mode = stat.S_IMODE(info.st_mode)
            item = {'mode': mode, 'path_b64': base64.b64encode(rel).decode(),
                    'type': None}
            if stat.S_ISREG(info.st_mode):
                item.update(type='file', size=info.st_size, sha256=sha_file(path))
            elif stat.S_ISDIR(info.st_mode):
                item['type'] = 'directory'
            elif stat.S_ISLNK(info.st_mode):
                target = os.fsencode(os.readlink(path))
                item.update(type='symlink', target_b64=base64.b64encode(target).decode(),
                            sha256=hashlib.sha256(target).hexdigest())
                dirs[:] = [x for x in dirs if x != name]
            else:
                raise ValueError(f'unsupported staged file type: {os.fsdecode(rel)}')
            records.append(item)
            attributes.append({'path_b64': item['path_b64'], 'uid': info.st_uid,
                               'gid': info.st_gid,
                               'flags': getattr(info, 'st_flags', 0)})
    records.sort(key=lambda item: base64.b64decode(item['path_b64']))
    attributes.sort(key=lambda item: base64.b64decode(item['path_b64']))
    digest = hashlib.sha256(json.dumps(records, sort_keys=True,
        separators=(',', ':')).encode()).hexdigest()
    root_stat = root.stat()
    root_attributes = {'mode': stat.S_IMODE(root_stat.st_mode),
                       'uid': root_stat.st_uid, 'gid': root_stat.st_gid,
                       'flags': getattr(root_stat, 'st_flags', 0)}
    return {'root': str(root), 'entries': len(records), 'records': records,
            'sha256': digest, 'attributes': attributes,
            'root_attributes': root_attributes}


def filesystem_type(root):
    """Return the type of the mounted filesystem containing root (FreeBSD)."""
    root = os.path.realpath(root)
    result = subprocess.run(['mount', '-p'], check=True, capture_output=True,
                            text=True)
    mounts = []
    for line in result.stdout.splitlines():
        fields = shlex.split(line)
        if len(fields) < 3:
            continue
        mountpoint = os.path.realpath(fields[1])
        try:
            if os.path.commonpath((root, mountpoint)) == mountpoint:
                mounts.append((len(os.fsencode(mountpoint)), fields[2]))
        except ValueError:
            continue
    if not mounts:
        raise ValueError('cannot identify source filesystem type')
    return max(mounts)[1]


def source_filesystem_policy(snapshot, fstype):
    """Normalize only ZFS's uniform, non-settable UF_ARCHIVE stat bit.

    ZFS on this host reports UF_ARCHIVE for every inode, but rejects chflags
    changes to that bit.  It is filesystem metadata, not a staged-tree flag.
    Requiring the bit on every entry and the root avoids masking per-file
    metadata; other bits are never changed.
    """
    uf_archive = 0x00000800
    flags = [item['flags'] for item in snapshot['attributes']]
    flags.append(snapshot['root_attributes']['flags'])
    if fstype == 'zfs' and flags and all(value == uf_archive for value in flags):
        for item in snapshot['attributes']:
            item['flags'] &= ~uf_archive
        snapshot['root_attributes']['flags'] &= ~uf_archive
        snapshot['source_filesystem'] = 'zfs'
        snapshot['normalized_source_flags'] = ['UF_ARCHIVE']
    else:
        snapshot['source_filesystem'] = fstype
        snapshot['normalized_source_flags'] = []
    return snapshot


def safe_paths(manifest):
    result = []
    for record in manifest['records']:
        raw = base64.b64decode(record['path_b64'], validate=True)
        path = PurePosixPath(os.fsdecode(raw))
        if path.is_absolute() or not path.parts or any(p in ('', '.', '..') for p in path.parts):
            raise ValueError('unsafe relative stage path in manifest')
        if str(path) != os.fsdecode(raw):
            raise ValueError('non-canonical path in stage manifest')
        result.append(os.fsdecode(raw))
    if len(result) != len(set(result)):
        raise ValueError('duplicate stage paths in manifest')
    return result


def validate_manifest(manifest):
    records = manifest.get('records')
    if not isinstance(records, list) or manifest.get('entries') != len(records):
        raise ValueError('stage manifest entry count mismatch')
    canonical = hashlib.sha256(json.dumps(records, sort_keys=True,
        separators=(',', ':')).encode()).hexdigest()
    if manifest.get('sha256') != canonical:
        raise ValueError('stage manifest digest mismatch')
    paths = safe_paths(manifest)
    if paths != sorted(paths, key=os.fsencode):
        raise ValueError('stage manifest paths are not sorted')
    attributes = manifest.get('attributes')
    if (not isinstance(attributes, list)
            or [x.get('path_b64') for x in attributes]
               != [x.get('path_b64') for x in records]):
        raise ValueError('stage manifest metadata path set mismatch')
    fstype = manifest.get('source_filesystem')
    normalized = manifest.get('normalized_source_flags')
    if not isinstance(fstype, str) or not fstype or not isinstance(normalized, list):
        raise ValueError('stage manifest filesystem metadata policy is missing')
    if normalized not in ([], ['UF_ARCHIVE']) or (normalized and fstype != 'zfs'):
        raise ValueError('unsupported stage filesystem flag normalization')


def verify(root, manifest):
    validate_manifest(manifest)
    actual = source_filesystem_policy(inventory(root), filesystem_type(root))
    for key in ('entries', 'records', 'sha256', 'attributes', 'root_attributes'):
        if actual[key] != manifest[key]:
            raise ValueError(f'stage snapshot mismatch: {key}')
    return actual['sha256']


def validate_archive(archive_path, manifest):
    validate_manifest(manifest)
    expected = {'.': ('directory', None, None, None)}
    record_by_path = {}
    symlinks = set()
    for record in manifest['records']:
        path = os.fsdecode(base64.b64decode(record['path_b64'], validate=True))
        record_by_path[path] = record
        kind = record['type']
        target = (os.fsdecode(base64.b64decode(record['target_b64'], validate=True))
                  if kind == 'symlink' else None)
        expected[path] = (kind, record['mode'], record.get('size'), target)
        if kind == 'symlink':
            symlinks.add(path)
    seen = set()
    with tarfile.open(archive_path, 'r:') as archive:
        for member in archive:
            name = member.name.removeprefix('./')
            path = PurePosixPath(name)
            if (path.is_absolute() or any(part in ('..', '') for part in path.parts)
                    or name in seen or name not in expected):
                raise ValueError('unsafe, duplicate, or unexpected path in stage archive')
            if any(str(path).startswith(link + '/') for link in symlinks):
                raise ValueError('stage archive contains a descendant of a symlink')
            seen.add(name)
            kind, mode, size, target = expected[name]
            actual_kind = ('directory' if member.isdir() else 'symlink' if member.issym()
                           else 'hardlink' if member.islnk() else
                           'file' if member.isfile() else 'unsupported')
            member_size = member.size
            if actual_kind == 'hardlink':
                target_name = member.linkname.removeprefix('./')
                target_path = PurePosixPath(target_name)
                if (target_path.is_absolute() or any(part in ('', '.', '..')
                        for part in target_path.parts)
                        or str(target_path) != target_name
                        or expected.get(str(target_path), (None,))[0] != 'file'):
                    raise ValueError('unsafe hardlink target in stage archive: ' + name)
                if str(target_path) not in seen:
                    raise ValueError('forward hardlink target is unsupported by bsdtar: ' + name)
                target_record = record_by_path[str(target_path)]
                if (target_record.get('size') != size
                        or target_record.get('sha256') != record_by_path[name].get('sha256')):
                    raise ValueError('stage hardlink target content disagrees with manifest')
                member_size = size
                actual_kind = 'file'
            if actual_kind != kind or (mode is not None and member.mode & 0o7777 != mode):
                raise ValueError('stage archive type or mode disagrees with manifest: ' + name)
            if size is not None and member_size != size:
                raise ValueError('stage archive size disagrees with manifest: ' + name)
            if target is not None and member.linkname != target:
                raise ValueError('stage archive symlink disagrees with manifest: ' + name)
    if seen != set(expected):
        raise ValueError('stage archive is missing manifest paths')


def port_snapshot_entries(manifest):
    origins, entries = manifest.get('origins'), manifest.get('entries')
    if (manifest.get('schema') != 1 or not isinstance(origins, list)
            or not isinstance(entries, list) or len(set(origins)) != len(origins)):
        raise ValueError('invalid worker port snapshot manifest')
    by_path = {}
    for item in entries:
        path = item.get('path')
        if not isinstance(path, str) or str(PurePosixPath(path)) != path:
            raise ValueError('non-canonical port snapshot path')
        parsed = PurePosixPath(path)
        if parsed.is_absolute() or any(part in ('', '.', '..') for part in parsed.parts):
            raise ValueError('unsafe port snapshot path')
        if not any(path.startswith(origin + '/') for origin in origins):
            raise ValueError('port snapshot path is outside selected origins')
        if path in by_path or not isinstance(item.get('size'), int):
            raise ValueError('duplicate or invalid port snapshot entry')
        if not isinstance(item.get('sha256'), str) or len(item['sha256']) != 64:
            raise ValueError('invalid port snapshot file hash')
        by_path[path] = item
    if not by_path:
        raise ValueError('empty worker port snapshot')
    return by_path


def extract_ports(args):
    archive_path, manifest_path = Path(args.archive), Path(args.manifest)
    manifest = json.loads(manifest_path.read_text())
    entries = port_snapshot_entries(manifest)
    if sha_file(archive_path) != manifest.get('archive_sha256'):
        raise ValueError('port snapshot archive SHA-256 mismatch')
    seen = set()
    with tarfile.open(archive_path, 'r:') as archive:
        for member in archive:
            name = member.name.removeprefix('./')
            path = PurePosixPath(name)
            if (path.is_absolute() or str(path) != name
                    or any(part in ('', '.', '..') for part in path.parts)
                    or name in seen or name not in entries or not member.isfile()):
                raise ValueError('unsafe, duplicate, or unexpected port archive member')
            seen.add(name)
            data = archive.extractfile(member)
            digest = hashlib.sha256()
            size = 0
            for block in iter(lambda: data.read(1024 * 1024), b''):
                digest.update(block)
                size += len(block)
            if size != entries[name]['size'] or digest.hexdigest() != entries[name]['sha256']:
                raise ValueError('port archive member disagrees with manifest: ' + name)
    if seen != set(entries):
        raise ValueError('port archive is missing manifest paths')
    destination = Path(args.destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError('refusing to overwrite existing port snapshot destination')
    destination.mkdir(mode=0o700, parents=False)
    try:
        subprocess.run(['tar', '-xpf', str(archive_path), '-C', str(destination)], check=True)
        actual = set()
        for parent, dirs, files in os.walk(destination, followlinks=False):
            for name in dirs:
                if (Path(parent) / name).is_symlink():
                    raise ValueError('symlink in extracted port snapshot')
            for name in files:
                path = Path(parent) / name
                if path.is_symlink() or not path.is_file():
                    raise ValueError('unsupported extracted port snapshot path')
                rel = path.relative_to(destination).as_posix()
                actual.add(rel)
                if (path.stat().st_size != entries[rel]['size']
                        or sha_file(path) != entries[rel]['sha256']):
                    raise ValueError('extracted port file disagrees with manifest: ' + rel)
        if actual != set(entries):
            raise ValueError('extracted port snapshot path set mismatch')
    except Exception:
        raise
    print(json.dumps({'result': 'PORT_INPUTS_VERIFIED', 'entries': len(entries),
                      'archive_sha256': manifest['archive_sha256'],
                      'destination': str(destination.resolve())}))


def create(args):
    root = Path(args.source_root).resolve(strict=True)
    manifest = source_filesystem_policy(inventory(root), filesystem_type(root))
    archive = Path(args.archive).resolve()
    manifest_path = Path(args.manifest).resolve()
    archive.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    paths_file = archive.with_suffix(archive.suffix + '.paths')
    if archive.exists() or manifest_path.exists() or paths_file.exists():
        raise ValueError('refusing to overwrite snapshot output')
    try:
        paths_file.write_text('.\n' + ''.join(x + '\n' for x in safe_paths(manifest)))
        subprocess.run(['tar', '-cpf', str(archive), '--no-recursion', '-C', str(root),
                        '-T', str(paths_file)], check=True)
        # Detect source mutation during archiving, including same-path replacements.
        if source_filesystem_policy(inventory(root), filesystem_type(root)) != manifest:
            raise ValueError('source stage changed while snapshot archive was created')
        manifest['archive_sha256'] = sha_file(archive)
        manifest['archive_bytes'] = archive.stat().st_size
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
    except Exception:
        archive.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)
        raise
    finally:
        paths_file.unlink(missing_ok=True)
    print(json.dumps({'result': 'SNAPSHOT_READY', 'entries': manifest['entries'],
                      'stage_sha256': manifest['sha256'],
                      'archive_sha256': manifest['archive_sha256'],
                      'archive_bytes': manifest['archive_bytes']}))


def extract(args):
    archive, manifest_path = Path(args.archive), Path(args.manifest)
    manifest_bytes = manifest_path.read_bytes()
    if (args.expected_manifest_sha256 is not None
            and hashlib.sha256(manifest_bytes).hexdigest() != args.expected_manifest_sha256):
        raise ValueError('stage manifest differs from explicit host pin')
    manifest = json.loads(manifest_bytes)
    validate_manifest(manifest)
    if sha_file(archive) != manifest.get('archive_sha256'):
        raise ValueError('snapshot archive SHA-256 mismatch')
    if archive.stat().st_size != manifest.get('archive_bytes'):
        raise ValueError('snapshot archive size mismatch')
    validate_archive(archive, manifest)
    dest = Path(args.destination)
    if dest.exists() or dest.is_symlink():
        raise ValueError('refusing to overwrite existing stage destination')
    dest.mkdir(mode=0o700, parents=False)
    try:
        subprocess.run(['tar', '-xpf', str(archive), '-C', str(dest)], check=True)
        verify(dest, manifest)
    except Exception:
        # Keep the partial destination for diagnosis; never silently retry over it.
        raise
    print(json.dumps({'result': 'GUEST_INPUTS_VERIFIED', 'entries': manifest['entries'],
                      'stage_sha256': manifest['sha256'],
                      'destination': str(dest.resolve())}))


def transfer(args):
    remote = f'{args.user}@{args.host}'
    isolated_opts = ['-F', '/dev/null', '-o', 'BatchMode=yes',
                '-o', 'IdentitiesOnly=yes', '-o', 'ForwardAgent=no',
                '-o', 'ClearAllForwardings=yes', '-o', 'GlobalKnownHostsFile=/dev/null',
                '-o', 'StrictHostKeyChecking=yes',
                '-o', f'UserKnownHostsFile={args.known_hosts}', '-i', args.identity,
                '-p', str(args.port)]
    ssh_opts = list(isolated_opts)
    scp_opts = list(isolated_opts)
    scp_opts[-1] = str(args.port)
    scp_opts[-2] = '-P'
    stem = 'builder' if args.kind == 'builder' else 'stage'
    remote_archive = args.remote_dir.rstrip('/') + '/' + stem + '.tar'
    remote_manifest = args.remote_dir.rstrip('/') + '/' + stem + '.json'
    remote_tool = args.remote_dir.rstrip('/') + '/worker-stage-transfer.py'
    if args.kind == 'builder':
        manifest = json.loads(Path(args.manifest).read_text())
        validate_builder_manifest(manifest)
        if args.expected_inputs_sha256 != manifest['inputs_sha256']:
            raise ValueError('local builder manifest differs from explicit host pin')
        if (sha_file(Path(args.archive)) != manifest.get('archive_sha256')
                or Path(args.archive).stat().st_size != manifest.get('archive_bytes')):
            raise ValueError('local builder archive differs from manifest')
    expected_manifest_sha256 = sha_file(Path(args.manifest))
    quoted_dir = shlex.quote(args.remote_dir)
    subprocess.run(['ssh', *ssh_opts, remote,
                    f'test ! -e {quoted_dir} && mkdir -m 700 {quoted_dir}'], check=True)
    subprocess.run(['scp', *scp_opts, args.archive, f'{remote}:{remote_archive}'], check=True)
    subprocess.run(['scp', *scp_opts, args.manifest, f'{remote}:{remote_manifest}'], check=True)
    subprocess.run(['scp', *scp_opts, str(Path(__file__).resolve()),
                    f'{remote}:{remote_tool}'], check=True)
    operation = ('ports-extract' if args.kind == 'ports' else
                 'builder-extract' if args.kind == 'builder' else 'extract')
    command_args = ['python3.12', remote_tool, operation, '--archive', remote_archive,
                    '--manifest', remote_manifest, '--destination', args.destination]
    if args.kind == 'builder':
        command_args.extend(['--expected-inputs-sha256', args.expected_inputs_sha256])
    elif args.kind == 'stage':
        command_args.extend(['--expected-manifest-sha256', expected_manifest_sha256])
    command = ' '.join(shlex.quote(x) for x in command_args)
    subprocess.run(['ssh', *ssh_opts, remote, command], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    snap = sub.add_parser('create')
    snap.add_argument('--source-root', required=True)
    snap.add_argument('--archive', required=True)
    snap.add_argument('--manifest', required=True)
    snap.set_defaults(run=create)
    builder = sub.add_parser('create-builder')
    builder.add_argument('--source-root', required=True)
    builder.add_argument('--archive', required=True)
    builder.add_argument('--manifest', required=True)
    builder.set_defaults(run=create_builder)
    builder_ext = sub.add_parser('builder-extract')
    builder_ext.add_argument('--archive', required=True)
    builder_ext.add_argument('--manifest', required=True)
    builder_ext.add_argument('--destination', required=True)
    builder_ext.add_argument('--expected-inputs-sha256', required=True)
    builder_ext.set_defaults(run=extract_builder)
    ext = sub.add_parser('extract')
    ext.add_argument('--archive', required=True)
    ext.add_argument('--manifest', required=True)
    ext.add_argument('--destination', required=True)
    ext.add_argument('--expected-manifest-sha256',
                     help='independent host pin required by strict transfer')
    ext.set_defaults(run=extract)
    port_ext = sub.add_parser('ports-extract')
    port_ext.add_argument('--archive', required=True)
    port_ext.add_argument('--manifest', required=True)
    port_ext.add_argument('--destination', required=True)
    port_ext.set_defaults(run=extract_ports)
    check = sub.add_parser('verify')
    check.add_argument('--root', required=True)
    check.add_argument('--manifest', required=True)
    check.set_defaults(run=lambda a: print(json.dumps({'result': 'VERIFIED',
        'stage_sha256': verify(a.root, json.loads(Path(a.manifest).read_text()))})))
    builder_check = sub.add_parser('verify-builder')
    builder_check.add_argument('--root', required=True)
    builder_check.add_argument('--manifest', required=True)
    builder_check.add_argument('--expected-inputs-sha256', required=True)
    def verify_builder(args):
        manifest = json.loads(Path(args.manifest).read_text())
        validate_builder_manifest(manifest)
        if args.expected_inputs_sha256 != manifest['inputs_sha256']:
            raise ValueError('builder-input digest differs from host-pinned digest')
        root = Path(args.root)
        if declared_builder_inputs(root) != manifest['inputs']:
            raise ValueError('builder closure differs from manifest')
        if builder_records(root, manifest['inputs']) != manifest['records']:
            raise ValueError('builder files differ from manifest')
        print(json.dumps({'result': 'BUILDER_INPUTS_VERIFIED',
                          'entries': len(manifest['inputs']),
                          'inputs_sha256': manifest['inputs_sha256']}))
    builder_check.set_defaults(run=verify_builder)
    xfer = sub.add_parser('transfer')
    for name in ('host', 'user', 'identity', 'known-hosts', 'remote-dir', 'destination'):
        xfer.add_argument('--' + name, required=True)
    xfer.add_argument('--port', type=int, required=True)
    xfer.add_argument('--archive', required=True)
    xfer.add_argument('--manifest', required=True)
    xfer.add_argument('--kind', choices=('stage', 'ports', 'builder'), default='stage')
    xfer.add_argument('--expected-inputs-sha256',
                      help='independent host pin required with --kind builder')
    xfer.set_defaults(run=transfer)
    args = parser.parse_args()
    try:
        args.run(args)
    except (OSError, ValueError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
