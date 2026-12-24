#!/usr/bin/env python3.12
"""Prepare explicit native control-plane package payload, without installation."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

from native_control_plane_provenance import ORIGINS, verify_native_control_plane_builds
from worker_package_build_provenance import verify_port_package_build
from package_runtime_dependencies import check_runtime_dependencies

CLIENT_ORIGINS = {'kubectl': 'sysutils/kubectl', 'kubeadm': 'sysutils/kubeadm'}
REQUIRED = {**ORIGINS, **CLIENT_ORIGINS}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def manifest(path):
    return json.loads(subprocess.check_output(['tar', '-xOf', str(path), '+COMPACT_MANIFEST']))


def order_packages(manifests, closure):
    closure.require_dependencies(manifests.values())
    closure.require_conflicts_absent(manifests.values())
    order, pending = [], set(manifests)
    while pending:
        ready = sorted(n for n in pending if set(manifests[n].get('deps', {})) <= set(order))
        if not ready:
            raise ValueError('cyclic package dependencies')
        order.extend(ready)
        pending.difference_update(ready)
    return order


def check_required_ports(manifests, ports):
    checks = {}
    for name, origin in REQUIRED.items():
        port = Path(ports) / origin
        pkgname = subprocess.check_output(['make', '-C', str(port), '-V', 'PKGNAME'], text=True).strip()
        if pkgname != name + '-' + manifests[name]['version']:
            raise ValueError('package version differs from current port: ' + name)
        declarations = subprocess.check_output(['make', '-C', str(port), '-V', 'RUN_DEPENDS'], text=True)
        checks[name] = check_runtime_dependencies(declarations, manifests[name])
    return checks


def validate(selection, ports, expected_abi, closure):
    if not isinstance(selection, list) or not selection:
        raise ValueError('nonempty package selection list required')
    items, manifests = {}, {}
    for item in selection:
        if not isinstance(item, dict):
            raise ValueError('invalid package selection')
        name, origin = item.get('name'), item.get('origin')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_+.-]+', name) or name in items:
            raise ValueError('invalid or duplicate package identity')
        raw = Path(item.get('archive', ''))
        if raw.is_symlink():
            raise ValueError('package archive must not be a symlink')
        path = raw.resolve(strict=True)
        if not (path.is_relative_to('/usr/obj') or path.is_relative_to('/var/cache/pkg')) or not path.is_file():
            raise ValueError('archive outside approved package roots')
        if sha(path) != item.get('sha256'):
            raise ValueError('archive digest mismatch: ' + name)
        m = manifest(path)
        if (not isinstance(m, dict) or m.get('name') != name or m.get('origin') != origin or
                m.get('version') != item.get('version') or m.get('abi') != expected_abi or
                m.get('prefix') != '/usr/local'):
            raise ValueError('archive manifest identity or ABI mismatch: ' + name)
        if name in REQUIRED and origin != REQUIRED[name]:
            raise ValueError('required package origin mismatch: ' + name)
        if name in REQUIRED and item.get('binding') != 'CURRENT_PORT_BUILD_VERIFIED':
            raise ValueError('required package needs current build proof: ' + name)
        if name not in REQUIRED and item.get('binding') != 'HASH_PINNED_EXISTING_ARCHIVE':
            raise ValueError('unrecognized dependency provenance: ' + name)
        items[name], manifests[name] = item, m
    if set(REQUIRED) - set(items):
        raise ValueError('missing required control-plane package')
    order = order_packages(manifests, closure)
    runtime_checks = check_required_ports(manifests, ports)
    evidence = verify_native_control_plane_builds([items[n] for n in ORIGINS], ports)
    for name, origin in CLIENT_ORIGINS.items():
        evidence[name] = verify_port_package_build(items[name], Path(ports) / origin)
    return items, manifests, order, evidence, runtime_checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--selection', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--expected-abi', required=True)
    args = parser.parse_args()
    ports, selection_path, work = args.ports.resolve(), args.selection.resolve(), args.work.resolve()
    if not all(p.is_relative_to('/usr/obj') for p in (ports, selection_path, work)) or work.exists():
        parser.error('inputs and new work must be under /usr/obj')
    helper = Path('/usr/src/tools/build/capimage/package_closure.py')
    spec = importlib.util.spec_from_file_location('package_closure', helper)
    closure = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(closure)
    items, manifests, order, evidence, runtime_checks = validate(json.loads(selection_path.read_text()), ports,
                                                  args.expected_abi, closure)
    os.umask(0o077)
    work.mkdir(mode=0o700)
    payload = work / 'payload'
    payload.mkdir(mode=0o700)
    records = []
    for name in order:
        item = items[name]
        destination = payload / (name + '.pkg')
        shutil.copyfile(item['archive'], destination)
        if sha(destination) != item['sha256']:
            raise ValueError('archive changed while copying: ' + name)
        records.append({k: item[k] for k in ('name', 'origin', 'version', 'binding', 'sha256')}
                       | {'source': item['archive'], 'file': destination.name})
    archive_path = work / 'payload.tar'
    with tarfile.open(archive_path, 'w') as tar:
        for record in records:
            path = payload / record['file']
            info = tar.gettarinfo(str(path), arcname='5bsd-control-packages/' + path.name)
            info.uid = info.gid = 0
            info.uname = info.gname = 'root'
            with path.open('rb') as stream:
                tar.addfile(info, stream)
    report = {'result': 'OFFLINE_CONTROL_PACKAGE_SET_PREPARED',
              'scope': 'hash-checked selected archives and declared dependency identities; four required packages have current-port build evidence; no solver, shared-library, base compatibility, image or runtime qualification',
              'ports_root': str(ports), 'selection_sha256': sha(selection_path),
              'preparer_sha256': sha(__file__), 'closure_helper_sha256': sha(helper),
              'abi': args.expected_abi, 'packages': records, 'build_provenance': evidence,
              'runtime_dependency_checks': runtime_checks,
              'payload_sha256': sha(archive_path)}
    (work / 'manifests.json').write_text(json.dumps(manifests, indent=2) + '\n')
    with (work / 'result.json').open('x') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')
    print(json.dumps({'result': report['result'], 'packages': len(records)}))


if __name__ == '__main__':
    main()
