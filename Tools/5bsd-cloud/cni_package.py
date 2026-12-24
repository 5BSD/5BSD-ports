"""Verify the maintained CNI port and return exact package payloads."""
import hashlib
import json
from pathlib import Path
import subprocess

CNI_NAMES = ('bridge', 'firewall', 'host-local', 'loopback', 'portmap', 'static', 'tuning')


def verified_cni_package(report_path, port):
    report_path, port = Path(report_path).resolve(), Path(port).resolve()
    if not all(path.is_relative_to('/usr/obj') for path in (report_path, port)):
        raise ValueError('CNI report and port must be under /usr/obj')
    sha = lambda data: hashlib.sha256(data).hexdigest()
    proof = json.loads(report_path.read_bytes())
    if any(proof.get(k) != 'PASS' for k in ('result', 'checksum', 'stage', 'check-plist', 'package')):
        raise ValueError('CNI build/stage/plist/package not verified')
    inputs = [port / 'Makefile', port / 'distinfo']
    inputs += sorted(path for path in (port / 'files').rglob('*') if path.is_file())
    if any(not path.resolve().is_relative_to(port) for path in inputs):
        raise ValueError('CNI port input escapes its directory')
    actual = {str(path.relative_to(port)): sha(path.read_bytes()) for path in inputs}
    if actual != proof.get('port_files_sha256'):
        raise ValueError('CNI port inputs changed since build')
    audit_path = report_path.parent / 'package-audit.json'
    audit = json.loads(audit_path.read_bytes())
    package = Path(audit['package']).resolve()
    if (not package.is_relative_to('/usr/obj') or audit.get('result') != 'PASS'
            or audit.get('payloads_match_stage') is not True or sha(package.read_bytes()) != audit['sha256']):
        raise ValueError('CNI package audit or identity mismatch')
    manifest = json.loads(subprocess.check_output(['tar', '-xOf', str(package), '+COMPACT_MANIFEST']))
    if (manifest['origin'] != 'net/containernetworking-plugins' or manifest != audit['manifest']
            or set(proof['binaries']) != set(CNI_NAMES)):
        raise ValueError('unexpected CNI package manifest or plugin set')
    payloads = {}
    for name in CNI_NAMES:
        data = subprocess.check_output(['tar', '-xOf', str(package), '/usr/local/libexec/cni/' + name], stderr=subprocess.PIPE)
        if sha(data) != proof['binaries'][name]:
            raise ValueError('CNI package payload mismatch: ' + name)
        payloads[name] = data
    evidence = dict(hashes=proof['binaries'], build_report_sha256=sha(report_path.read_bytes()),
                    package_audit_sha256=sha(audit_path.read_bytes()), package_sha256=audit['sha256'],
                    package_version=manifest['version'],
                    verifier_sha256=sha(Path(__file__).read_bytes()))
    return payloads, evidence
