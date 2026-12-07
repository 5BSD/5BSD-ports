#!/usr/bin/env python3.12
"""Build and retain an exact, current-source CNI package receipt.

This builds and packages the maintained CNI port in an isolated /usr/obj
work tree. Runtime networking qualification remains a separate gate.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from worker_package_build_provenance import port_inputs


CNI_NAMES = ('bridge', 'firewall', 'host-local', 'loopback', 'portmap', 'static', 'tuning')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(command, env, log):
    with Path(log).open('xb') as output:
        subprocess.run(command, env=env, stdout=output,
                       stderr=subprocess.STDOUT, check=True)


def run_checked_target(port, before, command, env, log):
    if port_inputs(port) != before:
        raise ValueError('CNI port inputs changed before build target')
    run(command, env, log)
    if port_inputs(port) != before:
        raise ValueError('CNI port inputs changed during build target')


def verify_package_identity(manifest, expected_version):
    if not isinstance(manifest, dict) or manifest.get('origin') != 'net/containernetworking-plugins':
        raise ValueError('unexpected CNI package origin')
    if not isinstance(expected_version, str) or not expected_version or manifest.get('version') != expected_version:
        raise ValueError('CNI package version does not match selected port version')


def package_archive(work, port):
    wrk = work / 'workdirs' / str(port).lstrip('/') / 'work'
    candidates = sorted(wrk.glob('pkg/*.pkg'))
    if len(candidates) != 1 or candidates[0].is_symlink() or not candidates[0].is_file():
        raise ValueError('expected exactly one real package archive in private work tree')
    return candidates[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--expected-portrevision', type=int, required=True)
    args = parser.parse_args()
    ports, work = args.ports.resolve(strict=True), args.work.absolute()
    if not ports.is_relative_to('/usr/obj') or work.exists() or not work.is_relative_to('/usr/obj'):
        parser.error('ports and new work directory must be under /usr/obj')
    port = ports / 'net/containernetworking-plugins'
    before = port_inputs(port)
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu'], text=True).strip())
    version_lines = subprocess.check_output(
        ['make', '-C', str(port), 'PORTSDIR=' + str(ports), '__MAKE_CONF=/dev/null',
         '-V', 'PORTREVISION', '-V', 'PKGVERSION'], text=True).splitlines()
    if len(version_lines) != 2 or not version_lines[1] or version_lines[1].strip() != version_lines[1]:
        parser.error('could not determine selected port revision and package version')
    revision, expected_version = version_lines
    if revision != str(args.expected_portrevision):
        parser.error(f'expected PORTREVISION {args.expected_portrevision}, found {revision!r}')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    (work / 'gotmp').mkdir()
    (work / 'gocache').mkdir()
    shutil.copyfile(__file__, work / 'builder.py')
    env = dict(os.environ)
    env.update(HOME=str(work), INSTALL_AS_USER='true', TMPDIR=str(work / 'gotmp'),
               GOTMPDIR=str(work / 'gotmp'),
               GOCACHE=str(work / 'gocache'), GOTOOLCHAIN='local',
               GOPROXY='off', GOSUMDB='off', GOFLAGS='-mod=vendor')
    base = ['make', '-C', str(port), 'PORTSDIR=' + str(ports), '__MAKE_CONF=/dev/null',
            'DISTDIR=' + str(ports / 'distfiles'), 'FETCH_CMD=/usr/bin/false',
            'WRKDIRPREFIX=' + str(work / 'workdirs'), 'PORT_DBDIR=' + str(work / 'options'),
            'DEFAULT_VERSIONS=go=1.26', 'NO_DEPENDS=yes', 'BATCH=yes',
            'MAKE_JOBS_NUMBER=' + str(cpus)]
    report = {'result': 'RUNNING',
              'scope': 'current CNI source build and package; no runtime qualification',
              'port_inputs': before, 'builder_sha256': sha(__file__),
              'portrevision': int(revision), 'expected_portrevision': args.expected_portrevision,
              'expected_package_version': expected_version,
              'logical_cpus': cpus, 'commands': [], 'tests':
              {'status': 'SEPARATE_RUNTIME_GATE', 'covered_by': 'CNI guest integration qualification'}}
    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    save()
    try:
        for target in ('checksum', 'patch', 'build', 'stage', 'check-plist', 'package'):
            cmd = ['nice', '-n', '20', *base, target]
            report['commands'].append(cmd)
            save()
            run_checked_target(port, before, cmd, env, work / f'{target}.log')
            report[target] = 'PASS'
            save()
        archive = package_archive(work, port)
        manifest = json.loads(subprocess.check_output(
            ['tar', '-xOf', str(archive), '+COMPACT_MANIFEST'], text=True))
        verify_package_identity(manifest, expected_version)
        payloads = {}
        for name in CNI_NAMES:
            data = subprocess.check_output(
                ['tar', '-xOf', str(archive), '/usr/local/libexec/cni/' + name],
                stderr=subprocess.PIPE)
            payloads[name] = hashlib.sha256(data).hexdigest()
        if port_inputs(port) != before:
            raise ValueError('CNI port inputs changed during package inspection')
        report.update(result='PASS', package_path=str(archive), package_sha256=sha(archive),
                      package_version=manifest['version'], package_origin=manifest['origin'],
                      package_payloads=payloads)
        save()
    except Exception as error:
        report.update(result='FAIL', error=f'{type(error).__name__}: {error}')
        save()
        raise
    print(json.dumps({k: report[k] for k in ('result', 'package_path', 'package_sha256',
                                              'package_version', 'package_origin', 'tests')}, indent=2))


if __name__ == '__main__':
    main()
