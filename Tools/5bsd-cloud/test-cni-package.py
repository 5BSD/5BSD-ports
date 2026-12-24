#!/usr/bin/env python3.12
"""Exercise CNI artifact rejection in a new isolated /usr/obj fixture."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import tarfile
from cni_package import CNI_NAMES, verified_cni_package

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new work under /usr/obj required')
w.mkdir(mode=0o700)
port = w / 'port'
(port / 'files').mkdir(parents=True)
(port / 'Makefile').write_text('fixture\n')
(port / 'distinfo').write_text('fixture\n')
(port / 'files/patch-example').write_text('fixture\n')
sha = lambda data: hashlib.sha256(data).hexdigest()
manifest = {'origin': 'net/containernetworking-plugins', 'version': 'fixture'}
package = w / 'fixture.pkg'
payloads = {name: ('fixture-' + name).encode() for name in CNI_NAMES}
with tarfile.open(package, 'w') as archive:
    entries = {'+COMPACT_MANIFEST': json.dumps(manifest).encode()}
    entries.update({'/usr/local/libexec/cni/' + name: data for name, data in payloads.items()})
    for name, data in entries.items():
        info = tarfile.TarInfo(name)
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
proof = {key: 'PASS' for key in ('result', 'checksum', 'stage', 'check-plist', 'package')}
proof.update(port_files_sha256={str(path.relative_to(port)): sha(path.read_bytes()) for path in port.rglob('*') if path.is_file()},
             binaries={name: sha(data) for name, data in payloads.items()})
audit = dict(package=str(package), result='PASS', payloads_match_stage=True, sha256=sha(package.read_bytes()), manifest=manifest)
report_path = w / 'build.json'
def write(value, metadata):
    report_path.write_text(json.dumps(value))
    (w / 'package-audit.json').write_text(json.dumps(metadata))
r = {'result': 'RUNNING', 'scope': 'Synthetic verifier rejection tests; not package or guest qualification', 'checks': []}
try:
    write(proof, audit)
    actual, evidence = verified_cni_package(report_path, port)
    assert actual == payloads and evidence['hashes'] == proof['binaries']
    r['checks'].append('valid-exact-payloads')
    for name in ('stale-input', 'added-input', 'package-hash', 'payload-hash', 'missing-plugin', 'failed-build'):
        changed = json.loads(json.dumps(proof))
        metadata = json.loads(json.dumps(audit))
        if name == 'stale-input':
            (port / 'Makefile').write_text('changed\n')
        elif name == 'added-input':
            (port / 'files/patch-new').write_text('new\n')
        elif name == 'package-hash':
            metadata['sha256'] = '0' * 64
        elif name == 'payload-hash':
            changed['binaries']['bridge'] = '0' * 64
        elif name == 'missing-plugin':
            del changed['binaries']['bridge']
        elif name == 'failed-build':
            changed['stage'] = 'FAIL'
        write(changed, metadata)
        try:
            verified_cni_package(report_path, port)
        except ValueError:
            r['checks'].append(name)
        else:
            raise AssertionError('accepted ' + name)
        (port / 'Makefile').write_text('fixture\n')
        (port / 'files/patch-new').unlink(missing_ok=True)
    r['result'] = 'PASS'
except Exception as error:
    r.update(result='FAIL', error=str(error))
(w / 'result.json').write_text(json.dumps(r, indent=2) + '\n')
print(json.dumps(r, indent=2))
raise SystemExit(r['result'] != 'PASS')
