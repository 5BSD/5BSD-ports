#!/usr/bin/env python3.12
"""Qualify kubectl 1.37.1_6 WebSocket close regression and package.
Run only through run-heavy-build.py after serialized builds finish. This performs
no guest, cluster, install, or live network operations; Go tests use loopback.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

PACKAGE = 'k8s.io/client-go/tools/remotecommand'
REGRESSION = 'TestWebSocketStreamCloseRefreshesExpiredWriteDeadline'
PKG_FILENAME = 'kubectl-1.37.1_6.pkg'
REQUIRED = {REGRESSION, 'TestWebSocketStreamClosePreservesWriteFailure'}
RELATIVE = Path('staging/src/k8s.io/client-go/tools/remotecommand')
SOURCE_SHA = '61bc61655786398a6c1ce644d66395a87a84ff11ed122707ea81028d459da652'
PATCH_SHA = 'e9099a89875c850d705fbcdb27e5a545c84bbe805d79e1fea811b22852f77390'
TEST_SHA = 'bb8a1c72b7e1821b5a4542f4b951780a11d49e66b6475b4a5205ea7075a7e8f4'
PORT_INPUTS = {
    'sysutils/kubectl/Makefile': 'd6612a2ce20070fb6007b388073ddaf7b3216544d74e6db1da55465e601a7b5d',
    'sysutils/kubectl/distinfo': 'c15178c1866f86bb047b219e24d34c70a63355c58abd58aa6ea90c3d035456ed',
    'sysutils/kubectl/pkg-descr': '7e235dd34c75ac0bc3d881e13e5d43d5fb29562b115fa5599467cf96fd48d30f',
    'sysutils/kubectl/files/patch-5bsd-upstream-tests': 'e8a7393c32457987492d0e90d3d8595c21bb9d565c94f90164f3ed76ad147697',
    'sysutils/kubectl/files/patch-websocket-close-deadline': '11d145e248c0373995a1316c6a73d8b6ce5dc59afc8f472a127b2f73da1fae61',
    'Mk/Uses/go.mk': '4d58460cfbd21aad9f31da0021dc4dd97cb14b7763a8463c7f3eaf786a6fc36c',
    'Mk/bsd.port.mk': '4f26d781a4515eb71db0de934999bf7e5d05b8ebdee9003a4f510b1ba2599c9c',
    'Tools/5bsd-cloud/run-heavy-build.py': '766087602762a29f2ceb254038c44c18c94d1fac51a64b9f1c4cabac8e7a314a',
}


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def source_manifest(root):
    result = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError('escaping source symlink')
            result[str(path.relative_to(root))] = {'symlink': os.readlink(path)}
        elif path.is_file():
            result[str(path.relative_to(root))] = {'sha256': sha(path)}
    return result


def check_revision(makefile):
    if not re.search(r'^PORTVERSION=\s*1\.37\.1$', makefile, re.M) or not re.search(r'^PORTREVISION=\s*6$', makefile, re.M):
        raise ValueError('kubectl 1.37.1_6 required')


def check_snapshot(port, port_names, inputs):
    current = {p.name for p in port.iterdir() if p.is_file()}
    current |= {str(p.relative_to(port)) for p in (port / 'files').rglob('*') if p.is_file()}
    if current != port_names or any(sha(Path(p)) != value for p, value in inputs.items()):
        raise ValueError('pinned rev6 input changed')


def verify_go(log, code, negative=False):
    if code != (1 if negative else 0):
        raise ValueError('unexpected Go test command exit')
    started, passed, failed = set(), set(), set()
    package_started = False
    terminal = None
    outputs, all_output = [], []
    for line in log.splitlines():
        if not line.lstrip().startswith('{'):
            continue
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise ValueError('malformed Go JSON evidence') from exc
        if not isinstance(event, dict):
            raise ValueError('invalid Go test event')
        if event.get('Package') != PACKAGE:
            if event.get('Action') in ('skip', 'fail'):
                raise ValueError('other package failed or skipped')
            continue
        action, test = event.get('Action'), event.get('Test')
        if action == 'output':
            all_output.append(event.get('Output', ''))
        if terminal:
            raise ValueError('Go event after package terminal')
        if action == 'skip':
            raise ValueError('Go test or package skipped')
        if not test and action == 'start':
            if package_started:
                raise ValueError('duplicate package start')
            package_started = True
        elif not package_started:
            raise ValueError('package start absent')
        elif test and action == 'run':
            if test in started:
                raise ValueError('duplicate test start')
            started.add(test)
        elif test and action in ('pass', 'fail'):
            if test not in started or test in passed | failed:
                raise ValueError('invalid test terminal')
            (passed if action == 'pass' else failed).add(test)
        elif action == 'output' and test == REGRESSION:
            outputs.append(event.get('Output', ''))
        elif not test and action in ('pass', 'fail'):
            terminal = action
    if not started or started != passed | failed:
        raise ValueError('missing or incomplete test execution')
    if negative:
        diagnostic = ''.join(outputs)
        if re.search(r'(^|\n)(?:panic:|fatal error:|WARNING: DATA RACE)', ''.join(all_output)):
            raise ValueError('unrelated fatal/race diagnostic')
        if started != {REGRESSION} or failed != {REGRESSION} or passed or terminal != 'fail':
            raise ValueError('not the specific pristine regression failure')
        if not re.search(r'websocket_close_deadline_test\.go:\d+: idle stream half-close: write tcp [^\n]+: i/o timeout(?:\n|$)', diagnostic):
            raise ValueError('expected expired-write-deadline diagnostic absent')
    elif failed or terminal != 'pass' or not REQUIRED <= passed:
        raise ValueError('patched package or required tests incomplete/failed')
    return {'result': 'EXPECTED_DEADLINE_FAILURE' if negative else 'PASS',
            'passed': sorted(passed), 'failed': sorted(failed)}


def verify_package(pkg_path, binary_path, packages_root):
    pkg_path, binary_path, packages_root = Path(pkg_path), Path(binary_path), Path(packages_root)
    if not pkg_path.resolve().is_relative_to(packages_root.resolve()):
        raise ValueError('package is outside private PACKAGES root')
    if not pkg_path.is_file() or pkg_path.stat().st_size == 0:
        raise ValueError('package artifact absent or empty')
    if not binary_path.is_file() or binary_path.stat().st_size == 0:
        raise ValueError('staged kubectl binary absent or empty')
    extracted = subprocess.run(['tar', '-xOf', str(pkg_path), '/usr/local/bin/kubectl'],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if extracted.returncode != 0:
        raise ValueError('cannot extract kubectl payload from package')
    staged = binary_path.read_bytes()
    if extracted.stdout != staged:
        raise ValueError('package kubectl payload differs from staged binary')
    return {
        'result': 'PASS',
        'package': str(pkg_path), 'package_size': pkg_path.stat().st_size,
        'package_sha256': sha(pkg_path),
        'staged_binary': str(binary_path), 'binary_size': binary_path.stat().st_size,
        'binary_sha256': sha(binary_path), 'package_payload_sha256': hashlib.sha256(extracted.stdout).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--draft', type=Path, required=True,
                        help='frozen r1 reviewer inputs under /usr/obj')
    parser.add_argument('--work', type=Path, required=True,
                        help='fresh qualification root under /usr/obj')
    args = parser.parse_args()
    ports, draft, work = (x.resolve() for x in (args.ports, args.draft, args.work))
    if not all(x.is_relative_to('/usr/obj') for x in (ports, draft, work)) or work.exists():
        parser.error('ports, draft, and fresh work must be under /usr/obj')
    port = ports / 'sysutils/kubectl'
    makefile = (port / 'Makefile').read_text()
    try:
        check_revision(makefile)
    except ValueError as error:
        parser.error(str(error))
    for rel, expected in PORT_INPUTS.items():
        path = ports / rel
        if not path.is_file() or sha(path) != expected:
            parser.error(f'rev6 input hash mismatch: {rel}')
    patch, test = draft / 'patch-websocket.go', draft / 'websocket_close_deadline_test.go'
    if sha(patch) != PATCH_SHA or sha(test) != TEST_SHA:
        parser.error('reviewed source patch/test identity differs')
    # The combined maintained port patch must contain the exact archived test.
    combined = (port / 'files/patch-websocket-close-deadline').read_text().splitlines(keepends=True)
    sections, section = [], []
    for line in combined:
        if line.startswith('--- ') and section:
            sections.append(section)
            section = []
        section.append(line)
    if section:
        sections.append(section)
    added_test = ''.join(line[1:] for sec in sections
                         for line in sec if line.startswith('+') and not line.startswith('+++ ')
                         and any(x.startswith('+++ staging/src/k8s.io/client-go/tools/remotecommand/websocket_close_deadline_test.go') for x in sec))
    if added_test.encode() != test.read_bytes():
        parser.error('maintained combined patch test does not match reviewed test')
    paths = [Path(__file__).resolve(), patch, test]
    paths += [ports / rel for rel in PORT_INPUTS]
    paths += [x for x in port.iterdir() if x.is_file()]
    paths += [x for x in (port / 'files').rglob('*') if x.is_file()]
    inputs = {str(path): sha(path) for path in sorted(set(paths))}
    port_names = {str(path.relative_to(port)) for path in paths if path.is_relative_to(port)}

    def guard():
        check_snapshot(port, port_names, inputs)

    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    if cpus < 1:
        parser.error('invalid logical CPU count')
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work / 'builder.py')
    report = {
        'result': 'RUNNING', 'scope': 'kubectl 1.37.1_6 client regression, full remotecommand normal/race suites, normal package build; no guest/cluster/install',
        'live_qualified': False, 'inputs': inputs, 'inputs_sha256': inputs,
        'builder_sha256': sha(Path(__file__)),
        'port_inputs': {name: sha(port / name) for name in sorted(port_names)},
        'logical_cpus': cpus, 'commands': [],
    }

    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')

    def run(label, command, extra_env=None):
        guard()
        report['commands'].append(command)
        save()
        env = dict(os.environ, INSTALL_AS_USER='true', GOTOOLCHAIN='local', GOMAXPROCS=str(cpus))
        if extra_env:
            env.update(extra_env)
        with (work / (label + '.log')).open('wb') as log:
            code = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=env).returncode
        (work / (label + '.exit')).write_text(str(code) + '\n')
        guard()
        return code

    def make_base(wrk):
        return ['nice', '-n', '20', 'make', '-C', str(port),
                'WRKDIRPREFIX=' + str(wrk), 'DEFAULT_VERSIONS=go=1.26',
                'NO_DEPENDS=yes', 'BATCH=yes', 'PORT_DBDIR=' + str(work / 'options'),
                'MAKE_JOBS_NUMBER=' + str(cpus),
                'PACKAGES=' + str(work / 'packages')]

    try:
        # Keep pristine test tree separate from canonical maintained package tree.
        test_wrk = work / 'test-workdirs'
        base = make_base(test_wrk)
        if run('checksum', base + ['checksum']):
            raise ValueError('checksum target failed')
        if run('extract', base + ['extract']):
            raise ValueError('extract target failed')
        if run('wrksrc', base + ['-V', 'WRKSRC']):
            raise ValueError('WRKSRC query failed')
        lines = (work / 'wrksrc.log').read_text().splitlines()
        if len(lines) != 1:
            raise ValueError('ambiguous WRKSRC')
        source = Path(lines[0]).resolve()
        if not source.is_relative_to(test_wrk.resolve()):
            raise ValueError('source outside isolated work tree')
        source_file = source / RELATIVE / 'websocket.go'
        if sha(source_file) != SOURCE_SHA:
            raise ValueError('pinned pristine upstream source differs')
        test_target = source / RELATIVE / test.name
        if test_target.exists():
            raise ValueError('pristine upstream unexpectedly contains regression test')
        report['pristine_source_sha256'] = sha(source_file)
        (work / 'pristine-source.json').write_text(json.dumps(source_manifest(source), sort_keys=True) + '\n')
        shutil.copyfile(test, test_target)
        if run('go-environment', base + ['-V', 'GO_ENV', '-V', 'GO_CMD', '-V', 'GO_WRKSRC']):
            raise ValueError('Go environment query failed')
        values = (work / 'go-environment.log').read_text().splitlines()
        if len(values) != 3:
            raise ValueError('ambiguous Go environment')
        assignments = dict(x.split('=', 1) for x in shlex.split(values[0]))
        if assignments.get('CGO_ENABLED') != '1' or Path(values[2]).resolve() != source:
            raise ValueError('race cgo/source environment differs')
        compiler = Path(values[1]).resolve()
        report['go_compiler'] = {'path': str(compiler), 'sha256': sha(compiler)}
        inputs[str(compiler)] = sha(compiler)
        flags = '-json -count=1 -mod=vendor -p=' + str(cpus)
        target = 'GO_TESTTARGET=./staging/src/k8s.io/client-go/tools/remotecommand'
        for label, options in [('negative', ' -run=^' + REGRESSION + '$'), ('positive', ''), ('race', ' -race')]:
            if label == 'positive':
                if run('apply-fix', ['patch', '-p0', '-d', str(source), '-i', str(patch)]):
                    raise ValueError('reviewed fix application failed')
                if sha(source_file) == SOURCE_SHA:
                    raise ValueError('fix did not change pristine source')
                report['patched_source_sha256'] = sha(source_file)
            snapshot = source_manifest(source)
            (work / (label + '-source.json')).write_text(json.dumps(snapshot, sort_keys=True) + '\n')
            test_cmd = base + [target, 'GO_TESTFLAGS=' + flags + options, 'do-test']
            if run(label + '-plan', base + [target, 'GO_TESTFLAGS=' + flags + options, '-n', 'do-test']):
                raise ValueError(label + ' test plan failed')
            code = run(label, test_cmd)
            if source_manifest(source) != snapshot:
                raise ValueError(label + ' modified extracted source')
            report[label] = verify_go((work / (label + '.log')).read_text(), code, label == 'negative')
            report[label]['log_sha256'] = sha(work / (label + '.log'))
            save()
        # Canonical port patch path: build a fresh, unmodified work tree through
        # maintained checksum/patch/stage/check-plist/package targets.
        pkg_wrk = work / 'package-workdirs'
        # bsd.port.mk enables PACKAGES publication only when PACKAGES exists
        # during make's initial parse.  Create the private repository root
        # before invoking the package target; otherwise the valid package is
        # left only under WRKDIR/pkg and the verifier cannot inspect PKGREPOSITORY.
        packages_root = work / 'packages'
        packages_root.mkdir()
        pkgbase = make_base(pkg_wrk)
        for target_name in ('checksum', 'patch', 'stage', 'check-plist', 'package'):
            if run('package-' + target_name, pkgbase + [target_name]):
                raise ValueError('package target failed: ' + target_name)
        wrksrc_cmd = pkgbase + ['-V', 'WRKSRC']
        if run('package-wrksrc', wrksrc_cmd):
            raise ValueError('package WRKSRC query failed')
        pkgroot = pkg_wrk / str(port).lstrip('/') / 'work'
        # PACKAGES points into this run's private work root; package(8) publishes
        # under PACKAGES/All while the stage remains under WRKDIRPREFIX.
        pkg_candidates = list(packages_root.glob('**/' + PKG_FILENAME))
        binary = pkgroot / 'stage/usr/local/bin/kubectl'
        if len(pkg_candidates) != 1:
            raise ValueError('expected exactly one ' + PKG_FILENAME + ' under private PACKAGES')
        report['package'] = verify_package(pkg_candidates[0], binary, packages_root)
        report['package_path'] = report['package']['package']
        report['package_sha256'] = report['package']['package_sha256']
        guard()
        report['result'] = 'PASS'
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    save()
    print(json.dumps(report, indent=2))
    return int(report['result'] != 'PASS')

if __name__ == '__main__':
    raise SystemExit(main())
