"""Bind a selected CRI-O archive to the current port's fresh build report."""
import hashlib
import json
import re
from pathlib import Path
from worker_package_build_provenance import port_inputs


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def requires_full_qualification(port):
    match = re.search(r'^PORTREVISION\s*[?:+]?=\s*(\d+)\s*$', (port / 'Makefile').read_text(), re.M)
    if match and int(match.group(1)) >= 15:
        return True
    return any(b'RequiredImageOS' in p.read_bytes() or b'required_image_os' in p.read_bytes()
               for p in (port / 'files').rglob('*') if p.is_file())


def verify_full_qualification(item, report, report_path, current_inputs):
    from crio_full_source_gate import verify_go, verify_ginkgo
    reference = item.get('candidate_record')
    digest = item.get('candidate_record_sha256')
    if not isinstance(reference, str) or not reference or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('handler-bearing CRI-O requires externally pinned candidate record')
    path = Path(reference).resolve()
    if not path.is_relative_to('/usr/obj') or sha(path) != digest:
        raise ValueError('CRI-O candidate record identity mismatch')
    record = json.loads(path.read_text())
    if report.get('candidate_record_sha256') != digest or record.get('port_inputs') != current_inputs:
        raise ValueError('CRI-O report lacks matching reviewed qualification record')
    helpers = record.get('qualification_helpers', {})
    expected_names = {'build-crio-package.py', 'crio_full_source_gate.py', 'package_runtime_dependencies.py'}
    if set(helpers) != expected_names or report.get('builder_sha256') != helpers['build-crio-package.py']:
        raise ValueError('CRI-O qualification builder identity mismatch')
    for name, expected in helpers.items():
        retained = report_path.parent / ('builder.py' if name == 'build-crio-package.py' else name)
        if sha(retained) != expected:
            raise ValueError('CRI-O retained qualification helper mismatch')
    tiers = record.get('tiers')
    results = report.get('full_source_tiers')
    if not isinstance(tiers, list) or not tiers or not isinstance(results, list) or len(results) != len(tiers):
        raise ValueError('CRI-O full-source qualification tiers missing')
    seen = set()
    evidence = []
    for tier, result in zip(tiers, results):
        name = tier.get('name')
        if not isinstance(name, str) or not re.fullmatch('[a-z][a-z0-9-]*', name) or name in seen:
            raise ValueError('CRI-O invalid qualification tier name')
        seen.add(name)
        if result.get('result') != 'PASS' or result.get('required_tests') != tier['required_tests'] or result.get('required_specs') != tier.get('ginkgo', []):
            raise ValueError('CRI-O qualification tier does not match reviewed tests')
        log = report_path.parent / (name + '.go.json')
        stderr = report_path.parent / (name + '.stderr')
        ginkgo = report_path.parent / (name + '.ginkgo.json')
        wanted = {'log_sha256': (log, result.get('log_sha256')), 'stderr_sha256': (stderr, result.get('stderr_sha256'))}
        if tier.get('ginkgo'):
            wanted['ginkgo_report_sha256'] = (ginkgo, result.get('ginkgo_report_sha256'))
        elif result.get('ginkgo_report_sha256') is not None:
            raise ValueError('CRI-O unexpected Ginkgo report')
        for raw_path, expected in wanted.values():
            if not isinstance(expected, str) or sha(raw_path) != expected:
                raise ValueError('CRI-O raw qualification log identity mismatch')
        verify_go(log, tier['package'], tier['required_tests'])
        if tier.get('ginkgo'):
            verify_ginkgo(ginkgo, tier['ginkgo'])
        for raw_path, expected in wanted.values():
            if sha(raw_path) != expected:
                raise ValueError('CRI-O qualification log changed during verification')
        evidence.append({'tier': name, **{key: expected for key, (_, expected) in wanted.items()}})
    if sha(path) != digest:
        raise ValueError('CRI-O candidate record changed during verification')
    return {'candidate_record': str(path), 'candidate_record_sha256': digest, 'full_source_tiers': evidence}


def verify_crio_build(item, port):
    reference = item.get('build_report')
    if not isinstance(reference, str) or not reference:
        raise ValueError('CRI-O selection requires a fresh build_report')
    raw_path = Path(reference)
    if raw_path.is_symlink():
        raise ValueError('CRI-O build report must not be a symlink')
    path = raw_path.resolve(strict=True)
    if not path.is_relative_to('/usr/obj'):
        raise ValueError('CRI-O build report must be under /usr/obj')
    raw = path.read_bytes()
    report = json.loads(raw)
    for step in ('result', 'checksum', 'patch', 'stage', 'check-plist', 'package'):
        if report.get(step) != 'PASS':
            raise ValueError('CRI-O fresh build did not pass ' + step)
    if report.get('port_inputs') != port_inputs(port):
        raise ValueError('CRI-O build report does not match current port inputs')
    qualification = {}
    if requires_full_qualification(port):
        qualification = verify_full_qualification(item, report, path, port_inputs(port))
    raw_archive = Path(item['archive'])
    if raw_archive.is_symlink():
        raise ValueError('CRI-O package archive must not be a symlink')
    archive = raw_archive.resolve(strict=True)
    if Path(report['package_path']).resolve() != archive or report['package_sha256'] != item['sha256'] or sha(archive) != item['sha256']:
        raise ValueError('CRI-O selected archive differs from fresh build')
    return {**qualification, 'build_report': str(path),
            'build_report_sha256': hashlib.sha256(raw).hexdigest(),
            'port_inputs_sha256': hashlib.sha256(json.dumps(
                port_inputs(port), sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
            'package_sha256': report['package_sha256'],
            'stage_binary_sha256': report['stage_binary_sha256']}
