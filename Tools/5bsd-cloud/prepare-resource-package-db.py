#!/usr/bin/env python3.12
"""Prepare isolated CRI-O build metadata from a qualified ocijail package.

Never installs files or runs package scripts. The input database is a snapshot
of the disposable guest; it is copied before replacing dependency metadata.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--runtime-proof', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    args = parser.parse_args()
    source, proof, work = (p.resolve() for p in
                           (args.database, args.runtime_proof, args.work))
    if not all(p.is_relative_to('/usr/obj') for p in (source, proof, work)):
        parser.error('all paths must be under /usr/obj')
    if work.exists() or not (source / 'local.sqlite').is_file():
        parser.error('new work directory and snapshot database required')
    evidence = json.loads(proof.read_text())
    package = Path(evidence['package']).resolve()
    if (evidence['result'] != 'PASS' or not package.is_relative_to('/usr/obj')
            or sha(package) != evidence['package_sha256']):
        parser.error('verified runtime package required')
    manifest = subprocess.check_output(['tar', '-xOf', str(package), '+MANIFEST'])
    metadata = json.loads(manifest)
    if metadata['name'] != 'ocijail' or metadata['origin'] != 'sysutils/ocijail':
        parser.error('expected ocijail package')
    os.umask(0o077)
    work.mkdir()
    shutil.copytree(source, work / 'db')
    (work / 'ocijail.manifest').write_bytes(manifest)
    env = dict(os.environ, INSTALL_AS_USER='true')
    base = ['/usr/local/sbin/pkg-static', '-o', 'PKG_DBDIR=' + str(work / 'db')]
    record = {'result': 'RUNNING', 'scope': 'Private dependency metadata only; no host installation',
              'runtime_proof_sha256': sha(proof), 'package_sha256': sha(package),
              'version': metadata['version'], 'commands': []}
    def save():
        (work / 'result.json').write_text(json.dumps(record, indent=2) + '\n')
    save()
    try:
        # register does not replace an existing record. unregister changes only
        # this private database; unlike delete, it never removes runtime files.
        commands = [base + ['unregister', '-f', '-y', 'ocijail'],
                    base + ['register', '-t', '-M', str(work / 'ocijail.manifest')],
                    base + ['query', '%n %v', 'ocijail']]
        for command in commands:
            response = subprocess.run(command, env=env, text=True, capture_output=True, timeout=120)
            record['commands'].append({'args': command, 'exit': response.returncode,
                                       'stdout': response.stdout, 'stderr': response.stderr})
            save()
            response.check_returncode()
        if response.stdout.strip() != 'ocijail ' + metadata['version']:
            raise RuntimeError('registered dependency version mismatch')
        record.update(result='PASS', database_sha256=sha(work / 'db/local.sqlite'))
    except Exception as error:
        record.update(result='FAIL', error=repr(error))
    finally:
        save()
    print(json.dumps(record, indent=2))
    return record['result'] != 'PASS'


if __name__ == '__main__':
    raise SystemExit(main())
