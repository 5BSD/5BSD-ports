"""Verify current OCIjail package receipt before deploying to a disposable guest."""
import hashlib
import json
import re
from pathlib import Path
import subprocess
from worker_package_build_provenance import verify_port_package_build

REQUIRED = ('checksum', 'patch', 'stage', 'check-plist', 'package',
            'test-ocijail-user', 'test-ocijail-id-validation',
            'resource-test-build', 'resource-test', 'rss-path-removed',
            'upstream-create-test')

GATE_FILES = ('test-ocijail-user.py', 'ocijail-user-test.cpp',
              'test-ocijail-id-validation.py', 'ocijail-id-validation-test.cpp')
GATE_MARKERS = {
    'test-ocijail-user.log': 'PASS: omitted and valid users accepted; explicit null rejected',
    'test-ocijail-id-validation.log': 'PASS: OCI uid and gid integer boundaries and invalid inputs',
    'resource-test.log': 'PASS 63 resource validation cases (no jail syscalls)',
    # E5-3 (ocijail r31): build-ocijail-package.py's static RSS-path check.
    'rss-path-removed.log': 'PASS rss path removed',
}

def require_digest(value, description):
    if not isinstance(value, str) or re.fullmatch(r'[0-9a-f]{64}', value) is None:
        raise ValueError(description + ' must be a lowercase SHA256 digest')
    return value

def file_sha(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing or symlinked evidence: ' + str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verify_gate_evidence(report, report_dir, tools):
    if file_sha(tools/'build-ocijail-package.py') != report.get('builder_sha256'):
        raise ValueError('runtime builder differs from maintained builder')
    pins = report.get('user_gate_inputs')
    if not isinstance(pins, dict) or set(pins) != set(GATE_FILES):
        raise ValueError('runtime regression test pins incomplete')
    for name in GATE_FILES:
        if file_sha(tools/name) != pins[name] or file_sha(report_dir/'user-gates'/name) != pins[name]:
            raise ValueError('runtime regression test input changed: '+name)
    for name, marker in GATE_MARKERS.items():
        path = report_dir/name
        file_sha(path)
        if marker not in path.read_text().splitlines():
            raise ValueError('runtime regression test log missing marker: '+name)
    path = report_dir/'upstream-create-test.log'
    file_sha(path)
    lines = path.read_text().splitlines()
    if not any(re.fullmatch(r'Ran 12 tests in [0-9.]+s', line) for line in lines) or not lines or lines[-1] != 'OK':
        raise ValueError('upstream create test log incomplete')

def verify_source_evidence(report, report_dir, port):
    work = report_dir/'workdirs'/str(Path(port).resolve()).lstrip('/')/'work'
    if work.is_symlink() or not work.is_dir():
        raise ValueError('retained runtime work tree missing')
    sources = list(work.glob('ocijail-*'))
    if len(sources) != 1 or sources[0].is_symlink() or not sources[0].is_dir():
        raise ValueError('ambiguous retained runtime source')
    source = sources[0]
    if file_sha(source/'ocijail/process.cpp') != report.get('user_gate_process_sha256'):
        raise ValueError('tested runtime process source changed')
    roots = (('source',source), ('json',work/'headers/include'),
             ('cli',work/'headers/CLI11-2.3.2/include'))
    found = {}
    for label, root in roots:
        if root.is_symlink() or not root.is_dir():
            raise ValueError('runtime header tree missing')
        for path in sorted(root.rglob('*')):
            if path.is_symlink():
                raise ValueError('symlink in runtime header tree')
            if path.is_file() and (label != 'source' or path.suffix in ('.h','.hpp','.hh','.hxx','.inc')):
                found[label+'/'+str(path.relative_to(root))] = file_sha(path)
    pins = report.get('header_inputs')
    if not isinstance(pins, dict) or not pins or found != pins:
        raise ValueError('runtime header inputs changed or incomplete')
    if any(not any(k.startswith(label+'/') for k in pins) for label in ('source','json','cli')):
        raise ValueError('runtime header input trees incomplete')

def verify_runtime(report_path, port, crio_archive):
    raw = Path(report_path)
    if raw.is_symlink():
        raise ValueError('runtime report must not be a symlink')
    report_path = raw.resolve(strict=True)
    if not report_path.is_relative_to('/usr/obj') or not report_path.is_file():
        raise ValueError('runtime report must be a regular file under /usr/obj')
    report = json.loads(report_path.read_text())
    if report.get('result') != 'PASS' or any(report.get(k) != 'PASS' for k in REQUIRED):
        raise ValueError('runtime build or required tests did not pass')
    if report.get('package_payload_matches_stage') is not True:
        raise ValueError('runtime build lacks stage/payload match')
    tools = Path(port).resolve().parents[1]/'Tools/5bsd-cloud'
    verify_gate_evidence(report, report_path.parent, tools)
    verify_source_evidence(report, report_path.parent, port)
    archive = report.get('package_path')
    digest = report.get('package_sha256')
    binary_digest = report.get('stage_binary_sha256')
    if not isinstance(archive, str):
        raise ValueError('runtime report lacks current package fields')
    require_digest(digest, 'runtime package digest')
    require_digest(binary_digest, 'runtime binary digest')
    evidence = verify_port_package_build({'archive': archive, 'sha256': digest,
                                         'build_report': str(report_path)}, port)
    payload = subprocess.check_output(['/usr/bin/tar','-xOf',archive,'/usr/local/bin/ocijail'])
    if hashlib.sha256(payload).hexdigest() != binary_digest:
        raise ValueError('runtime payload hash mismatch')
    manifest = json.loads(subprocess.check_output(['/usr/bin/tar','-xOf',archive,'+COMPACT_MANIFEST']))
    crio = json.loads(subprocess.check_output(['/usr/bin/tar','-xOf',str(crio_archive),'+COMPACT_MANIFEST']))
    # Deliberately require the exact pair for this qualification, even though
    # package dependency solvers may accept a newer compatible version.
    if (not isinstance(manifest.get('abi'), str) or not manifest['abi']
            or not isinstance(manifest.get('version'), str) or not manifest['version']
            or manifest.get('name') != 'ocijail' or manifest.get('origin') != 'sysutils/ocijail'
            or crio.get('deps',{}).get('ocijail',{}).get('version') != manifest.get('version')
            or manifest.get('abi') != crio.get('abi')):
        raise ValueError('CRI-O dependency version or ABI differs from runtime')
    return {'package':archive, 'package_sha256':digest, 'binary_sha256':binary_digest,
            'evidence':evidence, 'version':manifest['version'], 'abi':manifest['abi']}
