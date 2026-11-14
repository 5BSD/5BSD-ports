"""Bind a selected CRI-O archive to the current port's fresh build report."""
import hashlib
import json
from pathlib import Path


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def port_inputs(port):
    paths = [x for x in port.iterdir() if x.is_file()]
    paths += [x for x in (port / 'files').rglob('*') if x.is_file()]
    return {str(x.relative_to(port)): sha(x) for x in sorted(paths)}


def verify_crio_build(item, port):
    reference = item.get('build_report')
    if not isinstance(reference, str) or not reference:
        raise ValueError('CRI-O selection requires a fresh build_report')
    path = Path(reference).resolve()
    if not path.is_relative_to('/usr/obj'):
        raise ValueError('CRI-O build report must be under /usr/obj')
    raw = path.read_bytes()
    report = json.loads(raw)
    for step in ('result', 'checksum', 'patch', 'stage', 'check-plist', 'package'):
        if report.get(step) != 'PASS':
            raise ValueError('CRI-O fresh build did not pass ' + step)
    if report.get('port_inputs') != port_inputs(port):
        raise ValueError('CRI-O build report does not match current port inputs')
    archive = Path(item['archive']).resolve()
    if Path(report['package_path']).resolve() != archive or report['package_sha256'] != item['sha256'] or sha(archive) != item['sha256']:
        raise ValueError('CRI-O selected archive differs from fresh build')
    return {'build_report': str(path),
            'build_report_sha256': hashlib.sha256(raw).hexdigest(),
            'package_sha256': report['package_sha256'],
            'stage_binary_sha256': report['stage_binary_sha256']}
