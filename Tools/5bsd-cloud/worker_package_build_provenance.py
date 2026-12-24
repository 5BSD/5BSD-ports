"""Verify selected worker packages against successful port build receipts."""
import hashlib
import json
import os
from pathlib import Path

FROZEN_INPUT_ROOTS = (Path('/usr/obj'), Path('/usr/src'), Path('/usr/local/go126'))


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def port_inputs(port):
    """Match the maintained package builders' immutable port input map."""
    raw_port = Path(port)
    if raw_port.is_symlink():
        raise ValueError('worker port must not be a symlink')
    port = raw_port.resolve(strict=True)
    local_workdisk = Path('/mnt/workdisk')
    local_copy = port.is_relative_to(local_workdisk) and os.path.ismount(local_workdisk)
    if (not (port.is_relative_to('/usr/obj') or local_copy)
            or not (port / 'Makefile').is_file()):
        raise ValueError('worker port must be under /usr/obj or the mounted local work disk')
    paths = []
    for path in port.iterdir():
        if path.is_symlink():
            raise ValueError('worker port inputs must not contain symlinks')
        if path.name in ('.git', 'work'):
            continue
        if path.is_dir():
            if path.name != 'files':
                raise ValueError('unsupported nested worker port input directory: ' + path.name)
            # Nested directories under files/ (for example files/tests) are
            # inputs; every regular file is keyed by its relative path.
            for child in path.rglob('*'):
                if child.is_symlink():
                    raise ValueError('worker port inputs must not contain symlinks')
                if child.is_file():
                    paths.append(child)
                elif not child.is_dir():
                    raise ValueError('unsupported special worker port input')
        elif path.is_file():
            paths.append(path)
        else:
            raise ValueError('unsupported special worker port input')
    return {str(path.relative_to(port)): sha256(path) for path in sorted(paths)}


def verify_port_package_build(item, port):
    """Require a retained successful build report for this exact package."""
    reference = item.get('build_report')
    if not isinstance(reference, str) or not reference:
        raise ValueError('required worker package selection lacks build_report')
    raw_report_path = Path(reference)
    if raw_report_path.is_symlink():
        raise ValueError('worker package build report must not be a symlink')
    report_path = raw_report_path.resolve(strict=True)
    if not report_path.is_relative_to('/usr/obj') or not report_path.is_file():
        raise ValueError('worker package build report must be a regular file under /usr/obj')
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes)
    accepted_results = {
        'PASS',
        # cri-tools proves native packaging and Linux artifact compilation;
        # its guest/runtime execution remains an explicitly separate gate.
        'PASS_NATIVE_PACKAGE_LINUX_EXECUTION_AND_GUEST_RUNTIME_PENDING',
    }
    if report.get('result') not in accepted_results:
        raise ValueError('worker package build report is not a passing package build')
    current_inputs = port_inputs(port)
    if report.get('port_inputs') != current_inputs:
        raise ValueError('worker package build report does not match current port inputs')

    package = report.get('package_path')
    package_digest = report.get('package_sha256')
    package_record = report.get('package')
    if isinstance(package_record, dict):
        package = package or package_record.get('path')
        package_digest = package_digest or package_record.get('sha256')
    if not isinstance(package, str) or not isinstance(package_digest, str):
        raise ValueError('worker package build report lacks package path and digest')
    raw_package_path = Path(package)
    raw_archive_path = Path(item['archive'])
    if raw_package_path.is_symlink() or raw_archive_path.is_symlink():
        raise ValueError('worker package archive must not be a symlink')
    package_path = raw_package_path.resolve(strict=True)
    archive_path = raw_archive_path.resolve(strict=True)
    if (not package_path.is_relative_to('/usr/obj') or package_path != archive_path
            or package_digest != item.get('sha256')
            or sha256(package_path) != package_digest):
        raise ValueError('selected worker archive differs from its build report')

    builder_digest = report.get('builder_sha256')
    retained_builder = report_path.parent / 'builder.py'
    if (not isinstance(builder_digest, str) or len(builder_digest) != 64
            or not retained_builder.is_file() or retained_builder.is_symlink()
            or sha256(retained_builder) != builder_digest):
        raise ValueError('worker package build report lacks matching retained builder')

    pinned_inputs = {}
    for key in ('inputs_sha256', 'frozen_inputs'):
        values = report.get(key, {})
        if not isinstance(values, dict):
            raise ValueError('worker package report has invalid ' + key)
        pinned_inputs.update(values)
    for raw_path, expected in pinned_inputs.items():
        path = Path(raw_path)
        if (not path.is_absolute() or not any(path.is_relative_to(root)
                                              for root in FROZEN_INPUT_ROOTS)
                or path.is_symlink() or not path.is_file()
                or not isinstance(expected, str) or sha256(path) != expected):
            raise ValueError('worker package report has changed or unavailable frozen input')

    return {
        'build_report': str(report_path),
        'build_report_sha256': hashlib.sha256(report_bytes).hexdigest(),
        'builder_sha256': builder_digest,
        'port_inputs_sha256': hashlib.sha256(json.dumps(
            current_inputs, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
        'package_sha256': package_digest,
        'result': report['result'],
    }
