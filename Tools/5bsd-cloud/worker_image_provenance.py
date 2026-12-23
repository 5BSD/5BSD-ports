#!/usr/bin/env python3.12
"""Verify a worker image against its build inputs and selected package set."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from worker_base_repository import verify_base_repository


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def verify_worker_image(work, package_set_result, base_repository_provenance,
                        package_dir, base_source_commit):
    work = Path(work)
    result_path = Path(package_set_result)
    base_path = Path(base_repository_provenance)
    if not re.fullmatch(r'[0-9a-f]{40}', base_source_commit):
        raise ValueError('base source commit must be a full lowercase git hash')
    report = json.loads(result_path.read_text())
    if report.get('result') != 'OFFLINE_PACKAGE_SET_PREPARED':
        raise ValueError('current package-set result is not prepared')
    expected_result_sha = sha256(result_path)
    expected_payload_sha = report.get('payload_sha256')
    if not re.fullmatch(r'[0-9a-f]{64}', expected_payload_sha or ''):
        raise ValueError('current package-set payload digest is invalid')

    inputs_path = work / 'inputs.json'
    image_path = work / 'guest.img'
    sidecar_path = work / 'guest.img.host-sha256'
    for path in (inputs_path, image_path, sidecar_path):
        if not path.is_file() or path.is_symlink():
            raise ValueError(f'worker build artifact is missing or symlinked: {path.name}')
    inputs = json.loads(inputs_path.read_text())
    package_set = inputs.get('package_set')
    if not isinstance(package_set, dict):
        raise ValueError('worker inputs lack package-set provenance')
    if package_set.get('result_sha256') != expected_result_sha:
        raise ValueError('worker package-set result digest is stale')
    if package_set.get('payload_sha256') != expected_payload_sha:
        raise ValueError('worker package-set payload digest is stale')

    package_records = report.get('packages')
    if not isinstance(package_records, list) or not all(
            isinstance(package, dict) and all(
                isinstance(package.get(field), str)
                for field in ('name', 'version', 'sha256'))
            for package in package_records):
        raise ValueError('current package-set package identities are malformed')
    expected_packages = {
        package['name']: {'version': package['version'], 'sha256': package['sha256']}
        for package in package_records
    }
    if len(expected_packages) != len(package_records):
        raise ValueError('current package-set has duplicate package names')
    actual_packages = package_set.get('packages')
    if not isinstance(actual_packages, dict) or actual_packages != expected_packages:
        raise ValueError('worker package identities do not match current package set')
    required = {'ocijail': '_30', 'cri-o': '_70', 'kubelet': '_39'}
    for name, suffix in required.items():
        entry = actual_packages.get(name)
        if not isinstance(entry, dict) or not entry.get('version', '').endswith(suffix):
            raise ValueError(f'worker package set lacks required {name} {suffix}')
        archive = Path(package_dir) / (name + '-' + entry['version'] + '.pkg')
        if archive.is_symlink() or not archive.is_file():
            raise ValueError(f'current worker package archive is missing or indirect: {archive.name}')
        if sha256(archive) != entry['sha256']:
            raise ValueError(f'current worker package archive hash mismatch: {archive.name}')

    source = inputs.get('source_provenance')
    if not isinstance(source, dict) or source.get('git_commit') != base_source_commit:
        raise ValueError('worker source commit does not match base source head')
    base = inputs.get('base_repository')
    if not isinstance(base, dict) or base.get('receipt_sha256') != sha256(base_path):
        raise ValueError('worker base repository receipt is stale')
    try:
        verified_base = verify_base_repository(source, source['receipt'], base_path)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError('current base repository failed receipt/generation verification: '
                         + str(error)) from error
    if (verified_base['generation'] != base.get('generation')
            or verified_base['repository_root'] != base.get('repository_root')
            or verified_base['package_set_identity'] != base.get('package_set_identity')):
        raise ValueError('worker base repository identity does not match verified generation')
    kernel = inputs.get('kernel')
    if not isinstance(kernel, dict) or not re.fullmatch(
            r'[0-9a-f]{64}', kernel.get('sha256') or ''):
        raise ValueError('worker build inputs lack a staged kernel digest')

    image_sha = sha256(image_path)
    sidecar = sidecar_path.read_text().strip()
    sidecar_sha = sidecar.rsplit('=', 1)[-1].strip()
    if not re.fullmatch(r'[0-9a-f]{64}', sidecar_sha):
        raise ValueError('worker image host hash sidecar is malformed')
    if image_sha != sidecar_sha:
        raise ValueError('worker image does not match its host hash sidecar')
    return {
        'result': 'PASS',
        'image_sha256': image_sha,
        'package_set_result_sha256': expected_result_sha,
        'package_set_payload_sha256': expected_payload_sha,
        'base_source_commit': base_source_commit,
        'package_count': len(actual_packages),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--package-set-result', type=Path, required=True)
    parser.add_argument('--base-repository-provenance', type=Path, required=True)
    parser.add_argument('--package-dir', type=Path, required=True,
                        help='directory holding the selected ocijail, CRI-O and kubelet archives')
    parser.add_argument('--base-source-commit', required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(verify_worker_image(
            args.work, args.package_set_result, args.base_repository_provenance,
            args.package_dir, args.base_source_commit), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f'worker image provenance failed: {error}')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
