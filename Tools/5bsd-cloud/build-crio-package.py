#!/usr/bin/env python3.12
"""Build CRI-O in a new work tree; record source-to-package provenance.

Uses existing build dependencies and a private guest package database. Never
installs on the host. Run after timed guest tests, since compilation uses all CPUs.
"""
import argparse
from crio_full_source_gate import qualify, verify_source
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--candidate-record', type=Path, required=True)
    parser.add_argument('--candidate-record-sha256', required=True)
    args = parser.parse_args(argv)
    if bool(args.candidate_record) != bool(args.candidate_record_sha256):
        parser.error('candidate record and external SHA256 required together')
    ports, database, work = [x.resolve() for x in
                             (args.ports, args.database, args.work)]
    if not all(x.is_relative_to('/usr/obj') for x in (ports, database, work)):
        parser.error('all paths must be under /usr/obj')
    if work.exists() or not (database / 'local.sqlite').is_file():
        parser.error('new work directory and private package database required')
    port = ports / 'sysutils/cri-o'
    before = inputs(port)
    candidate = None
    if args.candidate_record:
        if sha(args.candidate_record) != args.candidate_record_sha256:
            parser.error("review record hash mismatch")
        candidate = json.loads(args.candidate_record.read_text())
        if candidate.get("revision") != 15 or candidate.get("status") != "SOURCE_ONLY_NOT_COMPILED_NOT_RUN":
            parser.error("this reviewed builder requires candidate revision15; no implicit legacy mode")
        if set(candidate.get("qualification_helpers", {})) != {"build-crio-package.py", "crio_full_source_gate.py", "package_runtime_dependencies.py"}:
            parser.error("complete qualification helper identity required")
        for name, expected in candidate["qualification_helpers"].items():
            if sha(Path(__file__).with_name(name)) != expected:
                parser.error("qualification helper changed: " + name)
        if candidate.get("ports_framework_inputs") != {"Mk/Uses/go.mk": sha(ports / "Mk/Uses/go.mk")}:
            parser.error("reviewed ports Go build rules changed")
        if before != candidate["port_inputs"]:
            parser.error("candidate port inputs differ from review record")
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work / 'builder.py')
    shutil.copyfile(Path(__file__).with_name('crio_full_source_gate.py'), work / 'crio_full_source_gate.py')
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
        for target in ('checksum', 'patch'):
            if candidate is not None and any(sha(Path(__file__).with_name(n)) != h for n, h in candidate['qualification_helpers'].items()):
                raise ValueError('qualification helper changed')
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
        if candidate is not None and any(sha(Path(__file__).with_name(n)) != h for n, h in candidate['qualification_helpers'].items()):
            raise ValueError('qualification helper changed')
        if inputs(port) != before:
            raise ValueError('port inputs changed during qualification')
        wrkdir = work / 'workdirs' / str(port).lstrip('/') / 'work'
        if candidate is not None:
            roots = list(wrkdir.glob('cri-o-*/go.mod'))
            if len(roots) != 1:
                raise ValueError('expected exactly one complete module')
            candidate_source = roots[0].parent
            report['full_source_tiers'] = qualify(candidate_source, work, env, cpus,
                                                   args.candidate_record, args.candidate_record_sha256)
            report['candidate_record_sha256'] = args.candidate_record_sha256
            save()
        # Run focused platform tests before the expensive production build.
        # Reuse the same work-local Go cache for tests and compilation.
        source = next(wrkdir.glob('cri-o-*/server/resource_update_freebsd.go'), None)
        if source is not None:
            command = ['nice', '-n', '20', '/usr/local/bin/go126', 'test',
                       '-mod=vendor', '-trimpath', '-count=1', '-v',
                       'server/resource_update_freebsd.go',
                       'server/resource_update_freebsd_test.go']
            test_env = dict(env, GOTOOLCHAIN='local', GOPROXY='off',
                            GOMAXPROCS=str(cpus),
                            GOCACHE=str(wrkdir / '.cache/go-build'),
                            GOTMPDIR=str(wrkdir))
            report['commands'].append(command)
            save()
            with (work / 'resource-validation.log').open('wb') as log:
                subprocess.run(command, cwd=source.parent.parent, env=test_env,
                               stdout=log, stderr=subprocess.STDOUT, check=True)
            report['resource_validation'] = 'PASS'
            report['resource_validation_scope'] = 'File-scoped FreeBSD conversion helper; live RPC qualification separate'
            save()
        cpu_source = next(wrkdir.glob('cri-o-*/internal/oci/resource_cpuset_freebsd.go'), None)
        if cpu_source is not None:
            command = ['nice', '-n', '20', '/usr/local/bin/go126', 'test',
                       '-mod=vendor', '-trimpath', '-count=1', '-v',
                       'internal/oci/resource_cpuset_freebsd.go',
                       'internal/oci/resource_cpuset_freebsd_test.go']
            test_env = dict(env, GOTOOLCHAIN='local', GOPROXY='off', CGO_ENABLED='1',
                            GOMAXPROCS=str(cpus),
                            GOCACHE=str(wrkdir / '.cache/go-build'),
                            GOTMPDIR=str(wrkdir))
            report['commands'].append(command)
            save()
            with (work / 'resource-identity.log').open('wb') as log:
                subprocess.run(command, cwd=cpu_source.parent.parent.parent, env=test_env,
                               stdout=log, stderr=subprocess.STDOUT, check=True)
            report['resource_identity_validation'] = 'PASS'
            save()
        persistence_source = next(wrkdir.glob('cri-o-*/internal/oci/resource_config_freebsd.go'), None)
        if persistence_source is not None:
            command = ['nice', '-n', '20', '/usr/local/bin/go126', 'test',
                       '-mod=vendor', '-trimpath', '-count=1', '-v',
                       'internal/oci/resource_config_freebsd.go',
                       'internal/oci/resource_config_freebsd_test.go']
            test_env = dict(env, GOTOOLCHAIN='local', GOPROXY='off',
                            GOMAXPROCS=str(cpus),
                            GOCACHE=str(wrkdir / '.cache/go-build'),
                            GOTMPDIR=str(wrkdir))
            report['commands'].append(command)
            save()
            with (work / 'resource-persistence.log').open('wb') as log:
                subprocess.run(command, cwd=persistence_source.parent.parent.parent,
                               env=test_env, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
            report['resource_persistence_validation'] = 'PASS'
            save()
        ordering_source = next(wrkdir.glob('cri-o-*/internal/oci/resource_update_guard_freebsd.go'), None)
        if ordering_source is not None:
            command = ['nice', '-n', '20', '/usr/local/bin/go126', 'test',
                       '-mod=vendor', '-trimpath', '-count=1', '-v',
                       'internal/oci/resource_update_guard_freebsd.go',
                       'internal/oci/resource_update_transaction.go',
                       'internal/oci/resource_update_transaction_freebsd_test.go']
            test_env = dict(env, GOTOOLCHAIN='local', GOPROXY='off',
                            GOMAXPROCS=str(cpus),
                            GOCACHE=str(wrkdir / '.cache/go-build'),
                            GOTMPDIR=str(wrkdir))
            report['commands'].append(command)
            save()
            with (work / 'resource-ordering.log').open('wb') as log:
                subprocess.run(command, cwd=ordering_source.parent.parent.parent,
                               env=test_env, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
            report['resource_ordering_validation'] = 'PASS'
            report['resource_ordering_scope'] = 'Guarded apply/publication, failure and panic release; live CRI/NRI coverage separate'
            save()
        snapshot_source = next(wrkdir.glob('cri-o-*/internal/lib/resource_spec_freebsd.go'), None)
        if snapshot_source is not None:
            command = ['nice', '-n', '20', '/usr/local/bin/go126', 'test',
                       '-mod=vendor', '-trimpath', '-count=1', '-v',
                       'internal/lib/resource_spec_freebsd.go',
                       'internal/lib/resource_spec_freebsd_test.go']
            test_env = dict(env, GOTOOLCHAIN='local', GOPROXY='off',
                            GOMAXPROCS=str(cpus),
                            GOCACHE=str(wrkdir / '.cache/go-build'),
                            GOTMPDIR=str(wrkdir))
            report['commands'].append(command)
            save()
            with (work / 'resource-snapshot.log').open('wb') as log:
                subprocess.run(command, cwd=snapshot_source.parent.parent.parent,
                               env=test_env, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
            report['resource_snapshot_validation'] = 'PASS'
            save()
        if inputs(port) != before:
            raise ValueError('port inputs changed during validation')
        for target in ('stage', 'check-plist', 'package'):
            if candidate['ports_framework_inputs'] != {'Mk/Uses/go.mk': sha(ports / 'Mk/Uses/go.mk')}:
                raise ValueError('ports Go build rules changed')
            if candidate is not None:
                verify_source(candidate_source, candidate)
                if sha(args.candidate_record) != args.candidate_record_sha256:
                    raise ValueError('review record changed')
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
        if candidate is not None:
            verify_source(candidate_source, candidate)
            if any(sha(Path(__file__).with_name(n)) != h for n,h in candidate['qualification_helpers'].items()):
                raise ValueError('qualification helper changed')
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
