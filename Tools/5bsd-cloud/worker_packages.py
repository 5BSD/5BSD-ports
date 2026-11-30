"""Verify a prepared package-set receipt for a disposable worker image."""
import hashlib
import json
from pathlib import Path
import posixpath
import subprocess
import tarfile


REQUIRED_PACKAGES = {
    'cri-o', 'kubelet', 'kubeadm', 'kube-proxy', 'ocijail',
    'conmon', 'containernetworking-plugins', 'cri-tools',
}
REQUIRED_PACKAGE_ORIGINS = {
    'cri-o': 'sysutils/cri-o',
    'kubelet': 'sysutils/kubelet',
    'kubeadm': 'sysutils/kubeadm',
    'kube-proxy': 'sysutils/kube-proxy',
    'ocijail': 'sysutils/ocijail',
    'conmon': 'sysutils/conmon',
    'containernetworking-plugins': 'net/containernetworking-plugins',
    'cri-tools': 'sysutils/cri-tools',
}


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verified_worker_packages(result_path):
    """Return package paths after checking set and payload provenance hashes.

    This proves these are the exact archives named by the prepared package-set
    receipt. It does not prove those archives match the current ports tree.
    """
    result_path = Path(result_path).resolve(strict=True)
    if not result_path.is_relative_to('/usr/obj') or not result_path.is_file():
        raise ValueError('package-set result must be a regular file under /usr/obj')
    report = json.loads(result_path.read_text())
    if report.get('result') != 'OFFLINE_PACKAGE_SET_PREPARED':
        raise ValueError('prepared package-set receipt required')
    if 'hash-pinned package dependency identities' not in report.get('scope', ''):
        raise ValueError('package-set report scope is not recognized')
    payload_dir = result_path.parent / 'payload'
    if payload_dir.is_symlink() or not payload_dir.is_dir():
        raise ValueError('package-set payload directory must be a real directory')
    payload_archive = result_path.parent / 'payload.tar'
    if payload_archive.is_symlink() or not payload_archive.is_file():
        raise ValueError('package-set payload archive must be a regular file')
    if sha256(payload_archive) != report.get('payload_sha256'):
        raise ValueError('package-set payload archive hash mismatch')
    packages = report.get('packages')
    if not isinstance(packages, list):
        raise ValueError('package-set package list missing')
    provenance = report.get('package_provenance')
    if report.get('package_provenance_schema') != 1 or not isinstance(provenance, list):
        raise ValueError('package archive provenance schema 1 required')
    provenance_by_name = {}
    for item in provenance:
        if not isinstance(item, dict):
            raise ValueError('invalid package archive provenance record')
        name = item.get('name')
        if not isinstance(name, str) or name in provenance_by_name:
            raise ValueError('invalid or duplicate package archive provenance identity')
        if item.get('binding') not in (
                'CURRENT_PORT_BUILD_VERIFIED', 'HASH_PINNED_EXISTING_ARCHIVE'):
            raise ValueError('unsupported package archive provenance binding')
        source = item.get('source')
        if not isinstance(source, str) or not Path(source).is_absolute():
            raise ValueError('package archive provenance source path missing')
        source_path = Path(source)
        if not (source_path.is_relative_to('/usr/obj')
                or source_path.is_relative_to('/var/cache/pkg')):
            raise ValueError('package archive provenance source outside approved artifact roots')
        if item.get('binding') == 'CURRENT_PORT_BUILD_VERIFIED' and name != 'cri-o':
            raise ValueError('unverified package claims current port build provenance')
        if (item.get('binding') == 'CURRENT_PORT_BUILD_VERIFIED'
                and not source_path.is_relative_to('/usr/obj')):
            raise ValueError('current build provenance cannot reference a package cache')
        provenance_by_name[name] = item
    expected_members = {
        '5bsd-worker-packages-r1/' + item.get('file'): item.get('sha256')
        for item in packages if isinstance(item, dict)
        and isinstance(item.get('file'), str)
    }
    bundled_hashes = {}
    with tarfile.open(payload_archive, mode='r|') as payload:
        for member in payload:
            if member.name not in expected_members or not member.isfile():
                continue
            if member.name in bundled_hashes:
                raise ValueError(f'duplicate package in payload tar: {member.name}')
            stream = payload.extractfile(member)
            if stream is None:
                raise ValueError(f'unreadable package in payload tar: {member.name}')
            digest = hashlib.sha256()
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
            bundled_hashes[member.name] = digest.hexdigest()

    found = {}
    paths = []
    for item in packages:
        if not isinstance(item, dict):
            raise ValueError('invalid package record')
        name = item.get('name')
        filename = item.get('file')
        digest = item.get('sha256')
        if not isinstance(name, str) or name in found:
            raise ValueError('invalid or duplicate package identity')
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise ValueError(f'invalid archive filename for {name}')
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValueError(f'invalid archive hash for {name}')
        archive = payload_dir / filename
        if archive.is_symlink() or not archive.is_file():
            raise ValueError(f'package archive missing or not regular: {name}')
        if sha256(archive) != digest:
            raise ValueError(f'package archive hash mismatch: {name}')
        tar_member = '5bsd-worker-packages-r1/' + filename
        if tar_member not in bundled_hashes:
            raise ValueError(f'package archive absent from payload tar: {name}')
        if bundled_hashes[tar_member] != digest:
            raise ValueError(f'package payload archive disagrees with receipt: {name}')
        manifest = json.loads(subprocess.check_output(
            ['tar', '-xOf', str(archive), '+COMPACT_MANIFEST'], text=True))
        if manifest.get('name') != name or manifest.get('version') != item.get('version'):
            raise ValueError(f'package manifest identity mismatch: {name}')
        expected_origin = REQUIRED_PACKAGE_ORIGINS.get(name)
        if expected_origin is not None and manifest.get('origin') != expected_origin:
            raise ValueError(f'package manifest origin mismatch: {name}')
        provenance_item = provenance_by_name.get(name)
        if (provenance_item is None or provenance_item.get('sha256') != digest
                or provenance_item.get('origin') != manifest.get('origin')
                or provenance_item.get('version') != manifest.get('version')):
            raise ValueError(f'package archive provenance does not match archive: {name}')
        if manifest.get('abi') not in ('FreeBSD:16:amd64', 'FreeBSD:16:*'):
            raise ValueError(f'unexpected package ABI: {name}')
        found[name] = archive
        paths.append(archive)
    if set(provenance_by_name) != set(found):
        raise ValueError('package archive provenance does not cover exact package set')
    build_provenance = report.get('build_provenance')
    if not isinstance(build_provenance, dict):
        raise ValueError('package build provenance map missing')
    claimed_builds = {name for name, item in provenance_by_name.items()
                      if item.get('binding') == 'CURRENT_PORT_BUILD_VERIFIED'}
    if claimed_builds != set(build_provenance):
        raise ValueError('package archive and build provenance claims disagree')
    if claimed_builds != {'cri-o'}:
        raise ValueError('CRI-O current port build provenance missing')
    missing = REQUIRED_PACKAGES - found.keys()
    if missing:
        raise ValueError('worker package set lacks: ' + ', '.join(sorted(missing)))
    return paths, {'result_sha256': sha256(result_path),
                   'payload_sha256': report['payload_sha256'],
                   'package_provenance_schema': 1,
                   'package_provenance': provenance,
                   'packages': {name: {'version': next(
                       item['version'] for item in packages if item['name'] == name),
                       'sha256': next(item['sha256'] for item in packages
                                      if item['name'] == name)}
                                for name in sorted(found)},
                   'scope': report['scope']}


def clear_package_conflicts(root, archives):
    """Remove only existing paths owned by selected /usr/local packages."""
    root_input = Path(root).absolute()
    root = root_input.resolve(strict=True)
    if root != root_input or not root.is_relative_to('/usr/obj') or root == Path('/usr/obj'):
        raise ValueError('package cleanup root must be a real disposable directory under /usr/obj')
    if not root.is_dir():
        raise ValueError('package cleanup root must be a directory')
    members = set()
    for archive in archives:
        for member in subprocess.check_output(
                ['tar', '-tf', str(archive)], text=True).splitlines():
            if member.startswith('+'):
                continue
            relative = member[2:] if member.startswith('./') else member
            if relative.startswith('/'):
                relative = relative[1:]
            if not relative.startswith('usr/local/'):
                raise ValueError('selected package has a path outside /usr/local')
            normalized = posixpath.normpath(relative)
            if normalized != relative.rstrip('/') or '..' in Path(relative).parts:
                raise ValueError('unsafe package path')
            members.add((relative.rstrip('/'), member.endswith('/')))
    if any(member.startswith('usr/local/libexec/cni/') for member, _ in members):
        for component in ('usr', 'usr/local', 'usr/local/libexec'):
            if (root / component).is_symlink():
                raise ValueError('symlink in CNI package destination parent')
        cni_parent = root / 'usr/local/libexec'
        cni_dir = cni_parent / 'cni'
        if cni_dir.is_symlink():
            cni_dir.unlink()
        elif cni_dir.is_dir():
            import shutil
            shutil.rmtree(cni_dir)
        elif cni_dir.exists():
            cni_dir.unlink()
    for member, is_dir in sorted(members):
        relative_path = Path(member)
        target = root / relative_path
        parent = root
        for part in relative_path.parts[:-1]:
            parent = parent / part
            if parent.is_symlink():
                raise ValueError('symlink in package destination parent: ' + str(parent))
        if target.is_symlink():
            target.unlink()
        elif target.is_dir():
            if not is_dir:
                try:
                    target.rmdir()
                except OSError as error:
                    raise ValueError('directory blocks package file: ' + str(target)) from error
        elif target.exists():
            target.unlink()


def install_worker_packages(pkg_static, root, archives, *, repo_config=None,
                            runner=subprocess.run):
    """Install pinned packages beneath root, without running package scripts."""
    pkg_static = Path(pkg_static).resolve(strict=True)
    root_input = Path(root).absolute()
    root = root_input.resolve(strict=True)
    if root != root_input:
        raise ValueError('package install root must not be a symlink')
    if not root.is_relative_to('/usr/obj') or root == Path('/usr/obj'):
        raise ValueError('package install root must be a disposable directory under /usr/obj')
    if not root.is_dir():
        raise ValueError('package install root must be a directory')
    clear_package_conflicts(root, archives)
    repos = str(repo_config) if repo_config is not None else '/nonexistent'
    command = [str(pkg_static), '-r', str(root), '-o', 'REPOS_DIR=' + repos,
               'add', '--force', '--no-scripts', *map(str, archives)]
    runner(command, check=True, cwd=str(root.parent))
    return command
