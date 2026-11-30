#!/usr/bin/env python3.12
"""Patch pinned kubelet sources and run selected unit suites or build guest tests.

Never installs anything. A passing selected suite is not Kubernetes conformance.
Root-dependent tests must also run in a disposable guest, not on the host.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

SUITES = {
    'cadvisor': './pkg/kubelet/cadvisor',
    'volume': './pkg/volume',
    'volume-fs': './pkg/volume/util/fs',
    'kuberuntime': './pkg/kubelet/kuberuntime',
    'prober-results': './pkg/kubelet/prober/results',
}


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs(port):
    files = [p for p in port.iterdir() if p.is_file()]
    files += [p for p in (port / 'files').rglob('*') if p.is_file()]
    return {str(p.relative_to(port)): sha(p) for p in sorted(files)}


def execution_result(log, exit_code):
    tests = {a: [] for a in ('pass', 'fail', 'skip')}
    for line in log.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        test, action = event.get('Test'), event.get('Action')
        if isinstance(test, str) and '/' not in test and action in tests:
            tests[action].append(test)
    result = 'FAIL' if exit_code or tests['fail'] else ('PASS' if tests['pass'] else 'NO_TESTS_RUN')
    return {'result': result, 'exit': exit_code, 'top_level_tests': tests}


PROBER_PACKAGE = 'k8s.io/kubernetes/pkg/kubelet/prober/results'
PROBER_TESTS = frozenset(('TestCacheOperations', 'TestUpdates',
                          'TestResult_ToPrometheusType', 'TestResult_String'))


def prober_execution_result(log, exit_code):
    """Require complete JSON evidence for every started test and named spec."""
    result = execution_result(log, exit_code)
    started, passed = set(), set()
    package_started = package_passed = False
    try:
        if exit_code:
            raise ValueError('go test exited unsuccessfully')
        for line in log.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                raise ValueError('malformed test JSON')
            if not isinstance(event, dict) or event.get('Package') != PROBER_PACKAGE:
                raise ValueError('invalid event or unexpected package')
            action, test = event.get('Action'), event.get('Test')
            if test is not None and (not isinstance(test, str) or not test):
                raise ValueError('invalid test name')
            if action in ('fail', 'skip'):
                raise ValueError('test or package failed or skipped')
            if action == 'start' and test is None:
                if package_started:
                    raise ValueError('duplicate package start')
                package_started = True
            elif not package_started or package_passed:
                raise ValueError('event outside package execution')
            elif action == 'run' and test is not None:
                if test in started:
                    raise ValueError('duplicate test start')
                started.add(test)
            elif action == 'pass' and test is not None:
                if test not in started or test in passed:
                    raise ValueError('invalid test completion')
                passed.add(test)
            elif action == 'pass' and test is None:
                package_passed = True
            elif action == 'output':
                pass
            elif action in ('pause', 'cont') and test in started and test not in passed:
                pass
            else:
                raise ValueError('invalid test action')
        if not package_passed or started != passed or not PROBER_TESTS <= passed:
            raise ValueError('missing test or package completion')
        result.update(result='PASS', verified_tests=sorted(passed))
    except ValueError as error:
        result.update(result='FAIL', oracle_error=str(error))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--suite', action='append', choices=SUITES, required=True)
    parser.add_argument('--compile-only', action='store_true',
                        help='Build test binaries for guest execution; do not run tests')
    args = parser.parse_args()
    ports, work = args.ports.resolve(), args.work.resolve()
    if not all(p.is_relative_to('/usr/obj') for p in (ports, work)):
        parser.error('ports and work must be under /usr/obj')
    if work.exists() or not (ports / 'sysutils/kubelet/Makefile').is_file():
        parser.error('new work directory and kubelet port required')
    if not args.compile_only and os.geteuid() == 0:
        parser.error('run host unit tests unprivileged; use a disposable guest for root tests')
    port = ports / 'sysutils/kubelet'
    before = inputs(port)
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work / 'runner.py')
    report = {'result': 'RUNNING', 'scope': 'Selected kubelet unit suites only; not guest workload or conformance acceptance',
              'mode': 'compile-only' if args.compile_only else 'execute',
              'uid': os.geteuid(), 'logical_cpus': cpus,
              'runner_sha256': sha(work / 'runner.py'),
              'port_inputs': before, 'commands': [], 'suites': {}}

    def save():
        tmp = work / 'result.tmp'
        tmp.write_text(json.dumps(report, indent=2) + '\n')
        tmp.replace(work / 'result.json')

    def unchanged():
        if inputs(port) != before:
            raise RuntimeError('port inputs changed during qualification')

    env = dict(os.environ, GOTOOLCHAIN='local', INSTALL_AS_USER='true',
               GOMAXPROCS=str(cpus))
    make = ['make', '-C', str(port), 'WRKDIRPREFIX=' + str(work / 'workdirs'),
            'DEFAULT_VERSIONS=go=1.26', 'NO_DEPENDS=yes', 'BATCH=yes',
            'PORT_DBDIR=' + str(work / 'options'), 'MAKE_JOBS_NUMBER=' + str(cpus)]
    save()
    try:
        for target in ('checksum', 'patch'):
            unchanged()
            cmd = ['nice', '-n', '20', *make, target]
            report['commands'].append(cmd)
            save()
            with (work / (target + '.log')).open('wb') as log:
                subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
            report[target] = 'PASS'
            save()
        source = Path(subprocess.check_output([*make, '-V', 'WRKSRC'], env=env, text=True).strip()).resolve()
        if not source.is_relative_to(work / 'workdirs'):
            raise RuntimeError('WRKSRC escaped isolated work directory')
        report['source'] = str(source)
        for suite in dict.fromkeys(args.suite):
            unchanged()
            cmd = ['nice', '-n', '20', 'go126', 'test', '-mod=vendor', '-p', str(cpus)]
            binary = work / (suite + '.test')
            cmd += ['-c', '-o', str(binary)] if args.compile_only else ['-count=1', '-json']
            cmd.append(SUITES[suite])
            report['commands'].append(cmd)
            row = {'result': 'RUNNING', 'package': SUITES[suite]}
            report['suites'][suite] = row
            save()
            logpath = work / (suite + '.log')
            suite_env = env
            if suite == 'prober-results':
                if not (source / 'go.work').is_file():
                    raise RuntimeError('prober-results requires the Kubernetes workspace')
                suite_env = dict(env, GOWORK=str(source / 'go.work'),
                                 GO_NO_VENDOR_CHECKS='1', GO111MODULE='on',
                                 GOPROXY='off', GOSUMDB='off', GOENV='off', GOFLAGS='')
                row['go_environment'] = {key: suite_env[key] for key in
                    ('GOWORK', 'GO_NO_VENDOR_CHECKS', 'GO111MODULE', 'GOPROXY',
                     'GOSUMDB', 'GOENV', 'GOFLAGS', 'GOTOOLCHAIN')}
            with logpath.open('wb') as log:
                result = subprocess.run(cmd, cwd=source, env=suite_env, stdout=log, stderr=subprocess.STDOUT)
            row.update(result='PASS' if result.returncode == 0 else 'FAIL', exit=result.returncode)
            if args.compile_only:
                if result.returncode == 0:
                    row.update(binary=str(binary), binary_sha256=sha(binary))
            else:
                classify = prober_execution_result if suite == 'prober-results' else execution_result
                row.update(classify(logpath.read_text(errors='replace'), result.returncode))
            save()
        unchanged()
        outcomes = {r['result'] for r in report['suites'].values()}
        report['result'] = 'FAIL' if 'FAIL' in outcomes else ('PASS' if outcomes == {'PASS'} else 'INCOMPLETE')
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    save()
    print(json.dumps({k: v for k, v in report.items() if k not in ('commands', 'port_inputs')}, indent=2))
    return 0 if report['result'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
