#!/usr/bin/env python3.12
"""Build CRI-O in a new work tree; record source-to-package provenance.

Uses existing build dependencies and a private guest package database. Never
installs on the host. Run after timed guest tests, since compilation uses all CPUs.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from package_runtime_dependencies import check_runtime_dependencies


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs(port):
    files = [p for p in port.iterdir() if p.is_file()]
    files += [p for p in (port / 'files').rglob('*') if p.is_file()]
    return {str(p.relative_to(port)): sha(p) for p in sorted(files)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    args = parser.parse_args()
    ports, database, work = [x.resolve() for x in
                             (args.ports, args.database, args.work)]
    if not all(x.is_relative_to('/usr/obj') for x in (ports, database, work)):
        parser.error('all paths must be under /usr/obj')
    if work.exists() or not (database / 'local.sqlite').is_file():
        parser.error('new work directory and private package database required')
    port = ports / 'sysutils/cri-o'
    before = inputs(port)
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work / 'builder.py')
    shutil.copyfile(Path(__file__).with_name('package_runtime_dependencies.py'),
                    work / 'package_runtime_dependencies.py')
    # Copy the database: package metadata must not depend on a live guest DB.
    shutil.copytree(database, work / 'package-db')
    env = dict(os.environ, INSTALL_AS_USER='true',
               PKG_DBDIR=str(work / 'package-db'))
    report = {'result': 'RUNNING', 'scope': 'Fresh current-port CRI-O build and package; not runtime or full dependency-build acceptance',
              'port_inputs': before, 'builder_sha256': sha(Path(__file__)),
              'database_sha256': sha(work / 'package-db/local.sqlite'),
              'logical_cpus': cpus, 'commands': []}
    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    save()
    try:
        base = ['make', '-C', str(port),
                'WRKDIRPREFIX=' + str(work / 'workdirs'),
                'PKG_DBDIR=' + str(work / 'package-db'), 'NO_DEPENDS=yes',
                'MAKE_JOBS_NUMBER=' + str(cpus)]
        for target in ('checksum', 'patch', 'stage', 'check-plist', 'package'):
            if inputs(port) != before:
                raise ValueError('port inputs changed during qualification')
            command = ['nice', '-n', '20', *base, target]
            report['commands'].append(command)
            save()
            with (work / (target + '.log')).open('wb') as log:
                subprocess.run(command, env=env, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
            report[target] = 'PASS'
            save()
        if inputs(port) != before:
            raise ValueError('port inputs changed during qualification')
        wrkdir = work / 'workdirs' / str(port).lstrip('/') / 'work'
        binary = wrkdir / 'stage/usr/local/bin/crio'
        archives = list((wrkdir / 'pkg').glob('*.pkg'))
        if len(archives) != 1:
            raise ValueError('expected exactly one package')
        archive = archives[0]
        manifest = json.loads(subprocess.check_output(
            ['tar', '-xOf', str(archive), '+COMPACT_MANIFEST']))
        declarations = subprocess.check_output(
            [*base, '-V', 'RUN_DEPENDS'], text=True, env=env)
        checks = check_runtime_dependencies(declarations, manifest)
        if len(checks) != 4:
            raise ValueError('expected all four runtime dependencies')
        if 'not registered' in (work / 'package.log').read_text():
            raise ValueError('unregistered package dependency')
        payload = subprocess.check_output(
            ['tar', '-xOf', str(archive), '/usr/local/bin/crio'])
        if hashlib.sha256(payload).hexdigest() != sha(binary):
            raise ValueError('packaged binary differs from staged binary')
        sources = list(wrkdir.glob('cri-o-*/server/container_create_freebsd.go'))
        if len(sources) != 1 or 'linprocfs' not in sources[0].read_text():
            raise ValueError('Linux procfs source patch is absent')
        shutil.copyfile(archive, work / archive.name)
        (work / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        report.update(result='PASS', runtime_dependencies=checks,
                      stage_binary=str(binary), stage_binary_sha256=sha(binary),
                      package_path=str(work / archive.name),
                      package_sha256=sha(work / archive.name),
                      linux_mount_source_sha256=sha(sources[0]))
    except Exception as error:
        report.update(result='FAIL', error=type(error).__name__ + ': ' + str(error))
    finally:
        save()
    print(json.dumps(report, indent=2))
    return report['result'] != 'PASS'


if __name__ == '__main__':
    raise SystemExit(main())
