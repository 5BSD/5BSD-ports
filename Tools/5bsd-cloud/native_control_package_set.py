"""Revalidate a prepared native control-plane package set before image use."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
from native_control_plane_provenance import ORIGINS, verify_native_control_plane_builds
from worker_package_build_provenance import verify_port_package_build

CLIENTS = {'kubectl': 'sysutils/kubectl', 'kubeadm': 'sysutils/kubeadm'}
REQUIRED = {**ORIGINS, **CLIENTS}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def local_validate(selection, local_ports, expected_abi, closure):
    """Recheck the pinned set with copied exact port inputs, without make on 9P."""
    if not isinstance(selection, list) or not selection:
        raise ValueError('nonempty package selection required')
    items, manifests = {}, {}
    for item in selection:
        if not isinstance(item, dict):
            raise ValueError('invalid selection')
        name, origin = item.get('name'), item.get('origin')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_+.-]+', name) or name in items:
            raise ValueError('invalid or duplicate package name')
        raw = Path(item.get('archive', ''))
        if raw.is_symlink():
            raise ValueError('indirect package archive')
        path = raw.resolve(strict=True)
        if not (path.is_relative_to('/usr/obj') or path.is_relative_to('/var/cache/pkg')) or sha(path) != item.get('sha256'):
            raise ValueError('package archive or digest mismatch')
        manifest = json.loads(subprocess.check_output(['tar', '-xOf', str(path), '+COMPACT_MANIFEST']))
        if (manifest.get('name') != name or manifest.get('origin') != origin or
                manifest.get('version') != item.get('version') or manifest.get('abi') != expected_abi or
                manifest.get('prefix') != '/usr/local'):
            raise ValueError('package manifest mismatch')
        if name in REQUIRED:
            if origin != REQUIRED[name] or item.get('binding') != 'CURRENT_PORT_BUILD_VERIFIED':
                raise ValueError('required package provenance mismatch')
        elif item.get('binding') != 'HASH_PINNED_EXISTING_ARCHIVE':
            raise ValueError('dependency provenance mismatch')
        items[name], manifests[name] = item, manifest
    if set(REQUIRED) - set(items):
        raise ValueError('required package missing')
    closure.require_dependencies(manifests.values())
    closure.require_conflicts_absent(manifests.values())
    order, pending = [], set(manifests)
    while pending:
        ready = sorted(n for n in pending if set(manifests[n].get('deps', {})) <= set(order))
        if not ready:
            raise ValueError('cyclic package dependencies')
        order.extend(ready); pending.difference_update(ready)
    evidence = verify_native_control_plane_builds([items[n] for n in ORIGINS], local_ports)
    for name, origin in CLIENTS.items():
        evidence[name] = verify_port_package_build(items[name], Path(local_ports) / origin)
    return items, manifests, order, evidence, None


def verify_set(report_path, selection_path, ports, validate, closure, *, local_ports_root=None):
    """Recheck archive, selection, payload and current-build proof bindings.

    validate is the maintained preparer's selection validator. This is not an
    image, base compatibility, dependency solver or runtime qualification.
    """
    raw = [Path(p) for p in (report_path, selection_path, ports)]
    if any(p.is_symlink() for p in raw):
        raise ValueError('control package evidence paths must not be symlinks')
    report_path, selection_path, ports = (p.resolve(strict=True) for p in raw)
    if not all(p.is_relative_to('/usr/obj') for p in (report_path, selection_path, ports)):
        raise ValueError('control package evidence must be under /usr/obj')
    report = json.loads(report_path.read_text())
    if report.get('result') != 'OFFLINE_CONTROL_PACKAGE_SET_PREPARED':
        raise ValueError('prepared control package set required')
    if report.get('ports_root') != str(ports) or report.get('selection_sha256') != sha(selection_path):
        raise ValueError('control package set selection or ports mismatch')
    selection = json.loads(selection_path.read_text())
    if local_ports_root is None:
        items, _, order, evidence, _ = validate(selection, ports, 'FreeBSD:16:amd64', closure)
    else:
        local = Path(local_ports_root)
        if (local.is_symlink() or local.resolve(strict=True) != local or
                not local.is_relative_to('/mnt/workdisk') or not os.path.ismount('/mnt/workdisk')):
            raise ValueError('local ports must be on mounted local workdisk')
        items, _, order, evidence, _ = local_validate(selection, local, 'FreeBSD:16:amd64', closure)
    records = report.get('packages')
    if not isinstance(records, list) or [r.get('name') for r in records] != order:
        raise ValueError('control package set order mismatch')
    if report.get('build_provenance') != evidence:
        raise ValueError('control package build evidence changed')
    if report.get('abi') != 'FreeBSD:16:amd64':
        raise ValueError('control package set ABI mismatch')
    runtime_checks = report.get('runtime_dependency_checks')
    if (not isinstance(runtime_checks, dict) or set(runtime_checks) != set(REQUIRED) or
            any(not isinstance(value, list) for value in runtime_checks.values())):
        raise ValueError('prepared port runtime dependency checks are incomplete')
    payload = report_path.parent / 'payload'
    archive = report_path.parent / 'payload.tar'
    if payload.is_symlink() or not payload.is_dir() or archive.is_symlink() or sha(archive) != report.get('payload_sha256'):
        raise ValueError('control package payload archive mismatch')
    selected = []
    expected_members = {}
    for record in records:
        name = record['name']
        item = items[name]
        filename = record.get('file')
        if filename != name + '.pkg' or any(record.get(k) != item.get(k) for k in ('name', 'origin', 'version', 'binding', 'sha256')) or record.get('source') != item.get('archive'):
            raise ValueError('control package record mismatch: ' + name)
        path = payload / filename
        if path.is_symlink() or not path.is_file() or sha(path) != item['sha256']:
            raise ValueError('control package payload mismatch: ' + name)
        selected.append(path)
        expected_members['5bsd-control-packages/' + filename] = item['sha256']
    seen = {}
    with tarfile.open(archive, 'r|') as tar:
        for member in tar:
            if member.name not in expected_members or member.name in seen or not member.isfile():
                raise ValueError('unexpected control package payload tar member')
            stream = tar.extractfile(member)
            if stream is None:
                raise ValueError('unreadable control package payload tar member')
            digest = hashlib.sha256()
            while data := stream.read(1024 * 1024):
                digest.update(data)
            seen[member.name] = digest.hexdigest()
    if seen != expected_members:
        raise ValueError('control package payload tar contents mismatch')
    return selected, {'report': str(report_path), 'report_sha256': sha(report_path),
                      'selection_sha256': sha(selection_path), 'payload_sha256': sha(archive),
                      'packages': records, 'build_provenance': evidence,
                      'runtime_dependency_checks': runtime_checks,
                      'port_validation_scope': (
                          'local direct port files rechecked against build receipts; '
                          'prior host-preparer PKGNAME and RUN_DEPENDS checks are retained, '
                          'but Mk and make environment are not independently revalidated locally'
                          if local_ports_root is not None else
                          'current host PKGNAME and RUN_DEPENDS checks rerun')}
