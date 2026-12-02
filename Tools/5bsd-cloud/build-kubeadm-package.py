#!/usr/bin/env python3.12
"""Build, test and retain a source-bound kubeadm package receipt."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from worker_package_build_provenance import port_inputs


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(command, env, log):
    with Path(log).open('xb') as output:
        subprocess.run(command, env=env, stdout=output,
                       stderr=subprocess.STDOUT, check=True,
                       preexec_fn=lambda: os.umask(0o022))


def package_archive(work, port):
    wrk = work / 'workdirs' / str(port).lstrip('/') / 'work'
    candidates = sorted(wrk.glob('pkg/*.pkg'))
    if len(candidates) != 1 or candidates[0].is_symlink() or not candidates[0].is_file():
        raise ValueError('expected exactly one real package archive in private work tree')
    return candidates[0]


def inspect_go_test_log(path):
    packages, failures, skips = set(), [], []
    for raw in Path(path).read_text().splitlines():
        try:
            event = json.loads(raw)
        except ValueError:
            continue  # make output and non-JSON diagnostics remain in the retained log
        if not isinstance(event, dict):
            continue
        action, package = event.get('Action'), event.get('Package')
        if action == 'fail':
            failures.append({'package': package, 'test': event.get('Test'),
                             'output': event.get('Output')})
        elif action == 'pass' and package and not event.get('Test'):
            packages.add(package)
        elif action == 'skip':
            skips.append({'package': package, 'test': event.get('Test')})
    if failures or not packages:
        raise ValueError(f'kubeadm Go test suite failed or produced no package passes: {failures[:5]}')
    return {'passed_packages': sorted(packages), 'skipped': skips,
            'failures': failures, 'scope': 'Go test targets reported by the port framework'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--expected-portrevision', type=int, required=True)
    args = parser.parse_args()
    ports, work = args.ports.resolve(strict=True), args.work.absolute()
    if not ports.is_relative_to('/usr/obj') or work.exists() or not work.is_relative_to('/usr/obj'):
        parser.error('ports and new work directory must be under /usr/obj')
    port = ports / 'sysutils/kubeadm'
    before = port_inputs(port)
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu'], text=True).strip())
    revision = subprocess.check_output(
        ['make', '-C', str(port), 'PORTSDIR=' + str(ports), '__MAKE_CONF=/dev/null', '-V', 'PORTREVISION'],
        text=True).strip()
    if revision != str(args.expected_portrevision):
        parser.error(f'expected PORTREVISION {args.expected_portrevision}, found {revision!r}')
    os.umask(0o077)
    work.mkdir(mode=0o700)
    (work / 'gotmp').mkdir()
    (work / 'gocache').mkdir()
    # Go's integration tests create Unix sockets beneath os.TempDir().  The
    # long, source-bound WRKDIR path exceeds sockaddr_un limits on 5BSD.
    short_tmp = Path(tempfile.mkdtemp(prefix='kadm-', dir='/tmp'))
    short_tmp.chmod(0o700)
    shutil.copyfile(__file__, work / 'builder.py')
    env = dict(os.environ)
    env.update(HOME=str(work), TMPDIR=str(work / 'gotmp'), GOTMPDIR=str(work / 'gotmp'),
               GOCACHE=str(work / 'gocache'), GOTOOLCHAIN='local', GOPROXY='off',
               GOSUMDB='off', GOFLAGS='-mod=vendor')
    base = ['make', '-C', str(port), 'PORTSDIR=' + str(ports), '__MAKE_CONF=/dev/null',
            'WRKDIRPREFIX=' + str(work / 'workdirs'), 'PORT_DBDIR=' + str(work / 'options'),
            'DEFAULT_VERSIONS=go=1.26', 'NO_DEPENDS=yes', 'BATCH=yes',
            'MAKE_JOBS_NUMBER=' + str(cpus), 'GO_TESTTARGET=./cmd/kubeadm/...',
            'MAKE_ENV=TMPDIR=' + str(short_tmp) + ' KUBEADM_PATH=' +
            str(work / 'workdirs' / str(port).lstrip('/') / 'work/bin/kubeadm'),
            f'GO_TESTFLAGS=-json -count=1 -p={cpus}']
    report = {'result': 'RUNNING',
              'scope': 'current kubeadm source build, ./cmd/kubeadm/... Go tests and package; not cluster qualification',
              'test_tmpdir': str(short_tmp),
              'port_inputs': before, 'builder_sha256': sha(__file__),
              'portrevision': int(revision), 'expected_portrevision': args.expected_portrevision,
              'logical_cpus': cpus, 'commands': []}
    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    save()
    try:
        for target in ('checksum', 'patch', 'build', 'test', 'stage', 'check-plist', 'package'):
            if port_inputs(port) != before:
                raise ValueError('kubeadm port inputs changed during build')
            cmd = ['nice', '-n', '20', *base, target]
            report['commands'].append(cmd)
            save()
            run(cmd, env, work / f'{target}.log')
            report[target] = 'PASS'
            if target == 'test':
                report['go_tests'] = inspect_go_test_log(work / 'test.log')
            save()
        archive = package_archive(work, port)
        manifest = json.loads(subprocess.check_output(
            ['tar', '-xOf', str(archive), '+COMPACT_MANIFEST'], text=True))
        if manifest.get('origin') != 'sysutils/kubeadm':
            raise ValueError('unexpected kubeadm package origin')
        payload = subprocess.check_output(
            ['tar', '-xOf', str(archive), '/usr/local/bin/kubeadm'], stderr=subprocess.PIPE)
        report.update(result='PASS', package_path=str(archive), package_sha256=sha(archive),
                      package_origin=manifest['origin'], package_version=manifest['version'],
                      binary_path='/usr/local/bin/kubeadm',
                      binary_sha256=hashlib.sha256(payload).hexdigest(), package_payload='PASS')
        save()
    except Exception as error:
        report.update(result='FAIL', error=f'{type(error).__name__}: {error}')
        save()
        raise
    finally:
        shutil.rmtree(short_tmp, ignore_errors=True)
    print(json.dumps({k: report[k] for k in ('result', 'package_path', 'package_sha256',
                                              'package_version', 'go_tests')}, indent=2))


if __name__ == '__main__':
    main()
