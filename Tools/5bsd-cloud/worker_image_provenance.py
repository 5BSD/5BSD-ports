#!/usr/bin/env python3.12
"""Verify a worker image against its build inputs and selected package set."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from worker_base_repository import verify_base_repository
from worker_image_receipt import IMAGE, RECEIPT, SCHEMA, sha256

# The worker packages the limits run needs.  Their revisions are the selected
# package set's (review 1 L9: hard-coding them made every bump, and the CPU
# profile's earlier set, fail here); a caller pins a revision with
# require_revisions / --require-revision.
WORKER_PACKAGES = ('ocijail', 'cri-o', 'kubelet')


def verify_worker_image(work, package_set_result, base_repository_provenance,
                        package_dir, base_source_commit, require_revisions=None):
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
    image_path = work / IMAGE
    receipt_path = work / RECEIPT
    sidecar_path = work / 'guest.img.host-sha256'
    for path in (inputs_path, image_path, receipt_path):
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
    for name in WORKER_PACKAGES:
        entry = actual_packages.get(name)
        if not isinstance(entry, dict):
            raise ValueError(f'worker package set lacks {name}')
        suffix = (require_revisions or {}).get(name)
        if suffix is not None and not entry.get('version', '').endswith(suffix):
            raise ValueError(f'worker package set has {name} {entry.get("version")}, required {suffix}')
        archive = Path(package_dir) / (name + '-' + entry['version'] + '.pkg')
        if archive.is_symlink() or not archive.is_file():
            raise ValueError(f'current worker package archive is missing or indirect: {archive.name}')
        if sha256(archive) != entry['sha256']:
            raise ValueError(f'current worker package archive hash mismatch: {archive.name}')
    for name in (require_revisions or {}):
        if name not in WORKER_PACKAGES:
            raise ValueError(f'no revision rule for {name}')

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
    # The kernel in the image root, and the staged kernel it was copied from,
    # are still the one the inputs name (review 1 M3 item 4).  What
    # kern.rdom.features that kernel reports is a boot check in the run, not
    # something an offline verifier can read (design 7).
    root_kernel = work / 'root/boot/kernel/kernel'
    if root_kernel.is_symlink() or not root_kernel.is_file() or sha256(root_kernel) != kernel['sha256']:
        raise ValueError('worker image root kernel does not match the build inputs')
    staged = Path(kernel.get('source') or '') / 'kernel'
    if not kernel.get('source') or staged.is_symlink() or not staged.is_file() or sha256(staged) != kernel['sha256']:
        raise ValueError('staged kernel is missing or changed since the worker build')

    # The receipt build-worker.py writes after mkimg binds the image bytes to
    # these inputs and this kernel (review 1 M3): a resumed build removes it
    # with the image before rewriting inputs.json, so an old image never passes
    # under new inputs.
    try:
        receipt = json.loads(receipt_path.read_text())
    except json.JSONDecodeError as error:
        raise ValueError('worker image receipt is malformed') from error
    if not isinstance(receipt, dict) or receipt.get('schema') != SCHEMA or receipt.get('image') != IMAGE:
        raise ValueError('worker image receipt has the wrong schema')
    if receipt.get('inputs_sha256') != sha256(inputs_path):
        raise ValueError('worker image receipt is for other build inputs')
    image_sha = sha256(image_path)
    if receipt.get('image_sha256') != image_sha:
        raise ValueError('worker image does not match its receipt')
    if receipt.get('kernel_sha256') != kernel['sha256']:
        raise ValueError('worker image receipt names another kernel')
    # The lab's host-side sidecar, if present, must name this image and hash.
    if sidecar_path.exists() or sidecar_path.is_symlink():
        if sidecar_path.is_symlink() or not sidecar_path.is_file():
            raise ValueError('worker image host hash sidecar is not a regular file')
        m = re.fullmatch(r'SHA256 \((.+)\) = ([0-9a-f]{64})', sidecar_path.read_text().strip())
        if not m or Path(m.group(1)).name != IMAGE or Path(m.group(1)).resolve() != image_path.resolve():
            raise ValueError('worker image host hash sidecar names another file')
        if m.group(2) != image_sha:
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
    parser.add_argument('--require-revision', action='append', default=[], metavar='NAME=SUFFIX',
                        help='require a worker package revision, for example ocijail=_31')
    args = parser.parse_args()
    revisions = {}
    for item in args.require_revision:
        name, sep, suffix = item.partition('=')
        if not sep or name not in WORKER_PACKAGES or not re.fullmatch(r'_[0-9]+', suffix):
            parser.error(f'--require-revision {item!r}: NAME=_N with NAME one of {", ".join(WORKER_PACKAGES)}')
        revisions[name] = suffix
    try:
        print(json.dumps(verify_worker_image(
            args.work, args.package_set_result, args.base_repository_provenance,
            args.package_dir, args.base_source_commit, revisions), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f'worker image provenance failed: {error}')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
