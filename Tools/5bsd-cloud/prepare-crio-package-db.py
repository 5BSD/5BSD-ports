#!/usr/bin/env python3.12
"""Prepare the private CRI-O build package database from verified packages.

Copies a reviewed snapshot database and replaces the records of the runtime
dependencies (conmon, ocijail, containernetworking-plugins) with the metadata
of freshly built, hash-pinned packages, so CRI-O's package declares current
versions. Never installs files or runs package scripts, and never touches the
host package database. The receipt is the result.json that build-crio-package.py
checks next to the database.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

PACKAGES = {'conmon': 'sysutils/conmon', 'ocijail': 'sysutils/ocijail',
            'containernetworking-plugins': 'net/containernetworking-plugins'}
PKG = '/usr/local/sbin/pkg-static'
SQLITE = '/usr/local/bin/sqlite3'
LIMITATIONS = [
    'Dependency metadata registered from the +MANIFEST of hash-pinned package files, '
    'not a guest-built full-table comparison.',
    'Nothing was installed and no package script ran; payloads and installed dependencies are not qualified.',
    'Records other than conmon, ocijail and containernetworking-plugins are those of the source snapshot.',
]


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def parse_package(text):
    name, separator, rest = text.partition('=')
    path, separator2, digest = rest.rpartition('=')
    if not separator or not separator2 or name not in PACKAGES or len(digest) != 64:
        raise ValueError('expected NAME=PATH=SHA256 for one of ' + ', '.join(PACKAGES))
    return name, Path(path).resolve(), digest


def reject_symlinks(root):
    # copytree would otherwise copy what a link points at, from outside the snapshot.
    for base, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            if (Path(base) / name).is_symlink():
                raise ValueError('symlink in the source database: ' + str(Path(base) / name))


def read_manifest(package):
    """Return the package's +MANIFEST bytes. Read the file once: the caller hashes the same bytes."""
    done = subprocess.run(['tar', '-xOf', '-', '+MANIFEST'], input=package, capture_output=True, check=True)
    return done.stdout


def checkpoint(database):
    # The reviewed snapshot is read with its WAL empty; leave it that way.
    answer = subprocess.check_output(
        [SQLITE, str(database / 'local.sqlite'), 'PRAGMA wal_checkpoint(TRUNCATE);'],
        text=True, timeout=120).strip()
    wal = database / 'local.sqlite-wal'
    if answer.split('|')[0] != '0' or (wal.exists() and wal.stat().st_size):
        raise RuntimeError('package database WAL did not checkpoint')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--source-receipt', type=Path, required=True)
    parser.add_argument('--package', action='append', required=True)
    parser.add_argument('--work', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        packages = [parse_package(text) for text in args.package]
    except ValueError as error:
        parser.error(str(error))
    if len({name for name, _, _ in packages}) != len(packages):
        parser.error('each package may be named once')
    source, receipt, work = (p.resolve() for p in (args.database, args.source_receipt, args.work))
    if not all(p.is_relative_to('/usr/obj') for p in [source, receipt, work] + [p for _, p, _ in packages]):
        parser.error('all paths must be under /usr/obj')
    if work.exists() or not (source / 'local.sqlite').is_file() or not receipt.is_file():
        parser.error('new work directory, snapshot database and its receipt required')
    try:
        reject_symlinks(source)
    except ValueError as error:
        parser.error(str(error))
    parent = json.loads(receipt.read_text())
    if parent.get('result') != 'PASS' or parent.get('database_sha256') != sha(source / 'local.sqlite'):
        parser.error('source database is not the reviewed receipt database')
    # Hash and parse the same bytes, so a file replaced after the check cannot be used.
    contents = {}
    for name, path, digest in packages:
        data = path.read_bytes() if path.is_file() else b''
        if not data or hashlib.sha256(data).hexdigest() != digest:
            parser.error('package hash mismatch: ' + name)
        contents[name] = data
    os.umask(0o077)
    work.mkdir()
    shutil.copytree(source, work / 'db', symlinks=True)
    env = dict(os.environ, INSTALL_AS_USER='true')
    base = [PKG, '-o', 'PKG_DBDIR=' + str(work / 'db')]
    record = {'result': 'RUNNING',
              'scope': 'Private dependency metadata only; no host installation, no package scripts',
              'limitations': LIMITATIONS,
              'source_database_sha256': sha(source / 'local.sqlite'),
              'source_receipt_sha256': sha(receipt), 'packages': [], 'commands': []}

    def save():
        (work / 'result.json').write_text(json.dumps(record, indent=2) + '\n')

    def run(command):
        response = subprocess.run(command, env=env, text=True, capture_output=True, timeout=120)
        record['commands'].append({'args': command, 'exit': response.returncode,
                                   'stdout': response.stdout, 'stderr': response.stderr})
        save()
        response.check_returncode()
        return response.stdout

    save()
    try:
        for name, path, digest in packages:
            manifest = read_manifest(contents[name])
            metadata = json.loads(manifest)
            if metadata['name'] != name or metadata['origin'] != PACKAGES[name]:
                raise RuntimeError('unexpected package identity: ' + name)
            manifest_path = work / (name + '.manifest')
            manifest_path.write_bytes(manifest)
            # register does not replace a record; unregister edits this private
            # database only and, unlike delete, never removes runtime files.
            run(base + ['unregister', '-f', '-y', name])
            run(base + ['register', '-t', '-M', str(manifest_path)])
            if run(base + ['query', '%n %v', name]).strip() != name + ' ' + metadata['version']:
                raise RuntimeError('registered version mismatch: ' + name)
            record['packages'].append({'name': name, 'version': metadata['version'],
                                       'package_sha256': digest})
        # Every dependency of the registered packages must exist in the snapshot.
        run(base + ['check', '-d', '-n'] + [name for name, _, _ in packages])
        checkpoint(work / 'db')
        record.update(result='PASS', database_sha256=sha(work / 'db/local.sqlite'))
    except Exception as error:
        record.update(result='FAIL', error=repr(error))
    finally:
        save()
    print(json.dumps(record, indent=2))
    return record['result'] != 'PASS'


if __name__ == '__main__':
    raise SystemExit(main())
