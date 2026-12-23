#!/usr/bin/env python3.12
"""Exercise worker-image/package-set/base-source provenance checks."""
import argparse
import hashlib
import importlib.util
import json
import tarfile
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--work', type=Path, required=True)
args = parser.parse_args()
work = args.work.resolve()
if not work.is_relative_to('/usr/obj') or work.exists():
    parser.error('new work directory under /usr/obj required')
work.mkdir(parents=True)
module_path = Path(__file__).with_name('worker_image_provenance.py')
spec = importlib.util.spec_from_file_location('worker_image_provenance', module_path)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
import worker_base_repository

source_commit = '8c99bb349c726e5a57a6e9d4c2c4f33f00a98e8b'
base_path = work / 'base-provenance.json'
repo_parent = work / 'repo'
generation = repo_parent / '16.fixture'
generation.mkdir(parents=True)
worker_base_repository.REPO_PARENT = repo_parent
latest = repo_parent / 'latest-built'
latest.symlink_to(generation.name)
catalog = {}
for name in ('meta', 'meta.conf', 'packagesite.pkg', 'data.pkg'):
    path = generation / name
    path.write_bytes(('fixture ' + name).encode())
    catalog[name] = hashlib.sha256(path.read_bytes()).hexdigest()
package_path = generation / '5BSD-set-base-16.fixture.pkg'
with tarfile.open(package_path, 'w') as package:
    manifest = json.dumps({'name': '5BSD-set-base', 'version': '16.fixture',
                           'abi': 'FreeBSD:16:amd64'}).encode()
    import io
    info = tarfile.TarInfo('+COMPACT_MANIFEST')
    info.size = len(manifest)
    package.addfile(info, io.BytesIO(manifest))
package_sha = hashlib.sha256(package_path.read_bytes()).hexdigest()
package_bytes = package_path.read_bytes()
source_receipt = work / 'source-provenance.json'
source_receipt.write_text('{"fixture":"source receipt"}\n')
source_evidence = {
    'receipt': str(source_receipt),
    'receipt_sha256': hashlib.sha256(source_receipt.read_bytes()).hexdigest(),
    'source_root': str(work / 'src'), 'git_commit': source_commit,
    'git_branch': 'fixture', 'worktree': 'clean',
    'status_sha256': '1' * 64, 'tracked_diff_sha256': '2' * 64,
    'untracked_files_sha256': '3' * 64,
}
base_path.write_text(json.dumps({
    'schema': 'org.5bsd.system-package-repository-provenance.v1',
    'record': 'system-packages', 'abi': 'FreeBSD:16:amd64',
    'generation': generation.name, 'repository_root': str(generation),
    'source_provenance_sha256': source_evidence['receipt_sha256'],
    'source_identity': {key: source_evidence[key] for key in (
        'source_root', 'git_commit', 'git_branch', 'worktree', 'status_sha256',
        'tracked_diff_sha256', 'untracked_files_sha256')},
    'catalog_files': catalog,
    'package_set_identity': {'name': '5BSD-set-base', 'version': '16.fixture',
                             'file': package_path.name, 'sha256': package_sha},
}) + '\n')
base_sha = hashlib.sha256(base_path.read_bytes()).hexdigest()
packages = [
    {'name': 'ocijail', 'version': '0.6.1.20261016_30'},
    {'name': 'cri-o', 'version': '1.37.0.g20260806_70'},
    {'name': 'kubelet', 'version': '1.36.1.g20260724_39'},
]
package_dir = work / 'packages'
package_dir.mkdir()
for package in packages:
    archive = package_dir / (package['name'] + '-' + package['version'] + '.pkg')
    archive.write_bytes(('fixture ' + package['name']).encode())
    package['sha256'] = hashlib.sha256(archive.read_bytes()).hexdigest()
result = {'result': 'OFFLINE_PACKAGE_SET_PREPARED', 'payload_sha256': 'd' * 64,
          'packages': packages}
result_path = work / 'package-set-result.json'
result_path.write_text(json.dumps(result))
image_path = work / 'guest.img'
image_path.write_bytes(b'disposable worker image fixture')
image_sha = hashlib.sha256(image_path.read_bytes()).hexdigest()
(work / 'guest.img.host-sha256').write_text(f'SHA256 ({image_path}) = {image_sha}\n')
inputs_path = work / 'inputs.json'

def save_inputs(result_sha=None, payload_sha=None, commit=None, selected=None):
    selected = selected or {p['name']: {'version': p['version'], 'sha256': p['sha256']}
                            for p in packages}
    inputs = {
        'package_set': {'result_sha256': result_sha or hashlib.sha256(
            result_path.read_bytes()).hexdigest(),
            'payload_sha256': payload_sha or result['payload_sha256'],
            'packages': selected},
        'source_provenance': {**source_evidence, 'git_commit': commit or source_commit},
        'base_repository': {'receipt_sha256': base_sha, 'generation': generation.name,
                            'repository_root': str(generation),
                            'package_set_identity': {
                                'name': '5BSD-set-base', 'version': '16.fixture',
                                'file': package_path.name, 'sha256': package_sha}},
        'kernel': {'sha256': 'e' * 64},
    }
    inputs_path.write_text(json.dumps(inputs))

cases = []
save_inputs()
cases.append({'case': 'accepts-image-bound-to-current-packages-and-base',
              'pass': helper.verify_worker_image(
                  work, result_path, base_path, package_dir, source_commit)['result'] == 'PASS'})

save_inputs(result_sha='0' * 64)
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    stale_result = False
except ValueError as error:
    stale_result = 'result digest is stale' in str(error)
cases.append({'case': 'rejects-stale-package-set-result', 'pass': stale_result})

save_inputs(payload_sha='0' * 64)
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    stale_payload = False
except ValueError as error:
    stale_payload = 'payload digest is stale' in str(error)
cases.append({'case': 'rejects-stale-package-payload', 'pass': stale_payload})

save_inputs(commit='f' * 40)
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    stale_source = False
except ValueError as error:
    stale_source = 'source commit does not match' in str(error)
cases.append({'case': 'rejects-stale-base-source', 'pass': stale_source})

save_inputs()
inputs = json.loads(inputs_path.read_text())
inputs['base_repository']['receipt_sha256'] = '0' * 64
inputs_path.write_text(json.dumps(inputs))
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    stale_base = False
except ValueError as error:
    stale_base = 'base repository receipt is stale' in str(error)
cases.append({'case': 'rejects-stale-base-repository', 'pass': stale_base})

save_inputs()
(generation / 'packagesite.pkg').write_bytes(b'modified catalog')
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    catalog_drift = False
except ValueError as error:
    catalog_drift = 'catalog/meta hash mismatch' in str(error)
cases.append({'case': 'rejects-base-repository-catalog-drift', 'pass': catalog_drift})
(generation / 'packagesite.pkg').write_bytes(b'fixture packagesite.pkg')

save_inputs()
other_generation = repo_parent / '16.other'
other_generation.mkdir()
latest.unlink()
latest.symlink_to(other_generation.name)
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    generation_drift = False
except ValueError as error:
    generation_drift = 'receipt is stale for latest-built' in str(error)
cases.append({'case': 'rejects-selected-generation-drift', 'pass': generation_drift})
latest.unlink()
latest.symlink_to(generation.name)

save_inputs()
source_receipt.write_text('{"fixture":"changed source receipt"}\n')
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    source_receipt_drift = False
except ValueError as error:
    source_receipt_drift = 'source provenance receipt changed' in str(error)
cases.append({'case': 'rejects-source-receipt-drift', 'pass': source_receipt_drift})
source_receipt.write_text('{"fixture":"source receipt"}\n')

save_inputs()
package_path.write_bytes(b'tampered base package')
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    archive_drift = False
except ValueError as error:
    archive_drift = '5BSD-set-base archive hash mismatch' in str(error)
cases.append({'case': 'rejects-base-package-tampering', 'pass': archive_drift})
package_path.write_bytes(package_bytes)

save_inputs()
target_archive = package_dir / 'cri-o-1.37.0.g20260806_70.pkg'
target_archive.write_bytes(b'tampered worker package')
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    package_archive_drift = False
except ValueError as error:
    package_archive_drift = 'current worker package archive hash mismatch' in str(error)
cases.append({'case': 'rejects-current-package-archive-drift',
              'pass': package_archive_drift})
target_archive.write_bytes(b'fixture cri-o')

bad_packages = {p['name']: {'version': p['version'], 'sha256': p['sha256']}
                for p in packages}
bad_packages['cri-o']['version'] = '1.37.0.g20260806_69'
save_inputs(selected=bad_packages)
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    stale_package = False
except ValueError as error:
    stale_package = 'do not match current package set' in str(error)
cases.append({'case': 'rejects-stale-package-version', 'pass': stale_package})

save_inputs()
image_path.write_bytes(b'modified worker image')
try:
    helper.verify_worker_image(work, result_path, base_path, package_dir, source_commit)
    image_drift = False
except ValueError as error:
    image_drift = 'does not match its host hash sidecar' in str(error)
cases.append({'case': 'rejects-image-hash-drift', 'pass': image_drift})

result_report = {'result': 'PASS' if all(case['pass'] for case in cases) else 'FAIL',
                 'scope': 'Offline worker image, package-set and base-source provenance only',
                 'helper_sha256': hashlib.sha256(module_path.read_bytes()).hexdigest(),
                 'cases': cases}
(work / 'result.json').write_text(json.dumps(result_report, indent=2) + '\n')
print(json.dumps(result_report, indent=2))
raise SystemExit(result_report['result'] != 'PASS')
