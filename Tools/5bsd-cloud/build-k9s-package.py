#!/usr/bin/env python3.12
"""Qualify an explicitly selected k9s port source and package under /usr/obj.

Run through run-heavy-build.py after timed guest tests. Builds and tests the
port in place, never installs packages on the host, and requires a hashed
offline Go module proxy seed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


MODULE = 'github.com/derailed/k9s'
TEST_TARGETS = ('./internal/port', './internal/client', './internal/model1')
REQUIRED_TESTS = {
    MODULE+'/internal/port': {'TestPFString', 'TestToTunnels'},
    MODULE+'/internal/client': {'TestConfigCurrentContext', 'TestMakeSAR',
                                'TestIsValidNamespace', 'TestSwitchContextSuccess',
                                'TestSwitchContextMinimalVersionCalls'},
    MODULE+'/internal/model1': {'TestTableDataComputeSortCol', 'TestRowsUpsert',
                                'TestParallelRender'},
}
QUALIFIED_PORTREVISION = 8


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def port_inputs(port):
    paths = [p for p in port.iterdir() if p.is_file()]
    paths += [p for p in (port/'files').rglob('*') if p.is_file()]
    return {str(p.relative_to(port)): sha(p) for p in sorted(paths)}


def tree_inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError('offline inputs must be a real directory')
    result = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError('offline inputs cannot contain symlinks: '+str(path))
        if path.is_file():
            result[str(path.relative_to(root))] = sha(path)
        elif not path.is_dir():
            raise ValueError('unsupported offline input: '+str(path))
    if not result:
        raise ValueError('offline inputs are empty')
    return result


def port_revision(port):
    text = (port/'Makefile').read_text()
    values = re.findall(r'^PORTREVISION\s*=\s*([0-9]+)\s*$', text, re.MULTILINE)
    if len(values) != 1:
        raise ValueError('one literal PORTREVISION required')
    return int(values[0])


def validate_candidate_revision(port, expected):
    actual = port_revision(port)
    if expected != QUALIFIED_PORTREVISION or actual != expected:
        raise ValueError('k9s qualification requires the explicitly selected reviewed PORTREVISION 8')
    return actual


def validate_test_target(port):
    makefile = (port/'Makefile').read_text()
    values = re.findall(r'^GO_TESTTARGET\s*=\s*(.*)$', makefile, re.MULTILINE)
    if len(values) != 1 or tuple(values[0].split()) != TEST_TARGETS:
        raise ValueError('k9s Makefile GO_TESTTARGET differs from qualification package set')
    if not re.search(r'^GO_TESTFLAGS\+=\s*-count=1\s*$', makefile, re.MULTILINE):
        raise ValueError('k9s Makefile must force uncached Go tests with -count=1')
    return True


def distinfo_hashes(port):
    values = {}
    for name, digest in re.findall(r'^SHA256 \(([^)]+)\) = ([0-9a-f]{64})$',
                                   (port/'distinfo').read_text(), re.MULTILINE):
        values[name] = digest
    if not values:
        raise ValueError('k9s distinfo has no SHA256 inputs')
    return values


def validate_offline(root, port):
    inventory = tree_inventory(root)
    expected = distinfo_hashes(port)
    for name, digest in expected.items():
        if inventory.get(name) != digest:
            raise ValueError('offline distfile missing or differs from distinfo: '+name)
    prefix = 'go/sysutils_k9s/pkg/mod/cache/download/'
    if not any(name.startswith(prefix) and name.endswith('.zip') for name in inventory):
        raise ValueError('offline Go module proxy cache missing k9s dependencies')
    return inventory


def verify_offline_manifest(root, port, manifest, expected_sha256):
    if manifest.is_symlink() or not manifest.is_file() or sha(manifest) != expected_sha256:
        raise ValueError('offline manifest digest mismatch')
    expected = json.loads(manifest.read_text())
    actual = validate_offline(root, port)
    if not isinstance(expected, dict) or expected != actual:
        raise ValueError('offline inputs differ from pinned inventory')
    return actual


def offline_make_args(distdir):
    proxy = distdir/'go/sysutils_k9s/pkg/mod/cache/download'
    return ['DISTDIR='+str(distdir), 'GO_GOPROXY=file://'+str(proxy),
            'GO_GOSUMDB=off', 'FETCH_CMD=/usr/bin/false']


def verify_go_tests(log):
    states = {pkg: {'started': set(), 'passed': set(), 'start': False, 'done': False}
              for pkg in REQUIRED_TESTS}
    for line in log.splitlines():
        stripped = line.lstrip()
        if not stripped.startswith('{'):
            continue  # ports make banners are not Go JSON events
        try:
            event = json.loads(stripped)
        except ValueError as error:
            raise ValueError('malformed Go JSON evidence') from error
        if not isinstance(event, dict):
            raise ValueError('invalid Go JSON event')
        pkg, action, test = event.get('Package'), event.get('Action'), event.get('Test')
        if pkg not in states:
            raise ValueError('unexpected package in k9s test output: '+str(pkg))
        if action not in {'start', 'run', 'pause', 'cont', 'output', 'pass', 'fail', 'skip'}:
            raise ValueError('unexpected Go test action: '+str(action))
        state = states[pkg]
        if action in ('fail', 'skip'):
            raise ValueError('Go test failure or skip: '+str(pkg)+' '+str(test or 'package'))
        if state['done']:
            raise ValueError('Go event after package completion: '+pkg)
        if action == 'start' and not test:
            if state['start']:
                raise ValueError('duplicate package start: '+pkg)
            state['start'] = True
        elif not state['start']:
            raise ValueError('Go event before package start: '+pkg)
        elif action == 'run' and test:
            if test in state['started']:
                raise ValueError('duplicate test start: '+pkg+' '+test)
            state['started'].add(test)
        elif action == 'pass' and test:
            if test not in state['started'] or test in state['passed']:
                raise ValueError('invalid test completion: '+pkg+' '+test)
            state['passed'].add(test)
        elif action == 'pass' and not test:
            if not state['started'] or state['started'] != state['passed']:
                raise ValueError('incomplete or empty package test run: '+pkg)
            state['done'] = True
        elif test and action in {'output', 'pause', 'cont'} and test not in state['started']:
            raise ValueError('test event before test start: '+pkg+' '+test)
    for pkg, state in states.items():
        if not state['start'] or not state['done']:
            raise ValueError('missing package start or terminal pass: '+pkg)
        if state['started'] != state['passed']:
            raise ValueError('test events are not fully accounted for: '+pkg)
        if not REQUIRED_TESTS[pkg] <= state['passed']:
            raise ValueError('missing required k9s test cases: '+pkg)
    return {pkg: sorted(state['passed']) for pkg, state in states.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--offline-input', type=Path, required=True)
    parser.add_argument('--offline-inventory', type=Path, required=True)
    parser.add_argument('--offline-inventory-sha256', required=True)
    parser.add_argument('--expected-portrevision', type=int, required=True)
    args = parser.parse_args()
    if args.offline_input.is_symlink():
        parser.error('offline inputs cannot be a symlink')
    ports, work, offline = args.ports.resolve(), args.work.resolve(), args.offline_input.resolve()
    if not all(path.is_relative_to('/usr/obj') for path in (ports, work, offline)):
        parser.error('ports, work and offline inputs must be under /usr/obj')
    if offline.is_relative_to(work) or work.is_relative_to(offline):
        parser.error('offline inputs and work directory must be separate')
    port = ports/'sysutils/k9s'
    if work.exists() or not (port/'Makefile').is_file():
        parser.error('existing k9s port and new work directory required')
    try:
        revision = validate_candidate_revision(port, args.expected_portrevision)
        validate_test_target(port)
    except ValueError as error:
        parser.error(str(error))
    if not re.fullmatch(r'[0-9a-f]{64}', args.offline_inventory_sha256):
        parser.error('pinned offline inventory SHA256 required')
    inventory_path = args.offline_inventory
    if inventory_path.is_symlink() or not inventory_path.resolve().is_relative_to('/usr/obj'):
        parser.error('offline inventory must be a regular file under /usr/obj')
    inventory_path = inventory_path.resolve()
    if inventory_path.is_relative_to(offline) or inventory_path.is_relative_to(work):
        parser.error('offline manifest must be outside the offline seed and work directory')
    try:
        offline_before = verify_offline_manifest(offline, port, inventory_path,
                                                 args.offline_inventory_sha256)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))

    before = port_inputs(port)
    builder_hash = sha(Path(__file__))
    framework_before = tree_inventory(ports/'Mk')
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work/'builder.py')
    distdir = work/'distfiles'
    report = {
        'result': 'RUNNING',
        'scope': 'k9s package plus bounded upstream Go tests; no live cluster or terminal acceptance',
        'port_inputs': before, 'builder_sha256': builder_hash,
        'ports_framework_sha256': framework_before,
        'offline_input': str(offline), 'offline_inventory_path': str(inventory_path),
        'offline_inventory_sha256': args.offline_inventory_sha256,
        'offline_inventory': offline_before, 'portrevision': revision,
        'expected_portrevision': args.expected_portrevision,
        'required_tests': {pkg: sorted(names) for pkg, names in REQUIRED_TESTS.items()},
        'test_targets': list(TEST_TARGETS), 'logical_cpus': cpus,
        'live_qualified': False, 'commands': [],
    }

    def save():
        (work/'result.json').write_text(json.dumps(report, indent=2, sort_keys=True)+'\n')

    env = dict(os.environ, INSTALL_AS_USER='true', GOTOOLCHAIN='local', GOMAXPROCS=str(cpus))
    base = ['make', '-C', str(port), 'WRKDIRPREFIX='+str(work/'workdirs'),
            'DEFAULT_VERSIONS=go=1.26', 'NO_DEPENDS=yes', 'BATCH=yes',
            'PORT_DBDIR='+str(work/'options'), 'MAKE_JOBS_NUMBER='+str(cpus),
            *offline_make_args(distdir),
            'GO_TESTTARGET='+' '.join(TEST_TARGETS),
            'GO_TESTFLAGS=-json -buildvcs=false -mod=vendor -count=1 -p='+str(cpus)]
    save()

    def unchanged():
        return (verify_offline_manifest(offline, port, inventory_path,
                                        args.offline_inventory_sha256) == offline_before and
                port_inputs(port) == before and sha(Path(__file__)) == builder_hash and
                tree_inventory(ports/'Mk') == framework_before)

    try:
        shutil.copytree(offline, distdir, symlinks=False)
        if tree_inventory(distdir) != offline_before or not unchanged():
            raise RuntimeError('offline input changed during private copy')
        report['offline_copy'] = 'PASS'
        save()
        for target in ('checksum', 'patch', 'build', 'test', 'stage', 'check-plist', 'package'):
            if not unchanged():
                raise RuntimeError('qualification source changed before '+target)
            command = ['nice', '-n', '20', *base, target]
            report['commands'].append(command)
            save()
            log_path = work/(target+'.log')
            with log_path.open('wb') as log:
                completed = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT)
            (work/(target+'-exit-status')).write_text(str(completed.returncode)+'\n')
            if completed.returncode:
                raise RuntimeError(target+' exited '+str(completed.returncode))
            if not unchanged():
                raise RuntimeError('qualification source changed during '+target)
            report[target] = 'PASS'
            if target == 'test':
                report['tests'] = {
                    'required': {pkg: sorted(names) for pkg, names in REQUIRED_TESTS.items()},
                    'passed': verify_go_tests(log_path.read_text()),
                    'log_sha256': sha(log_path),
                }
            save()

        if not unchanged():
            raise RuntimeError('qualification source changed before payload verification')
        wrkdir = work/'workdirs'/str(port).lstrip('/')/'work'
        packages = list((wrkdir/'pkg').glob('*.pkg'))
        if len(packages) != 1:
            raise RuntimeError('expected exactly one k9s package')
        package = packages[0]
        binary = wrkdir/'stage/usr/local/bin/k9s'
        binary_hash = sha(binary)
        extract = ['tar', '-xOf', str(package), '/usr/local/bin/k9s']
        report['commands'].append(extract)
        save()
        with (work/'payload-stderr.log').open('wb') as err:
            payload = subprocess.run(extract, stdout=subprocess.PIPE, stderr=err)
        (work/'payload-exit-status').write_text(str(payload.returncode)+'\n')
        if payload.returncode or hashlib.sha256(payload.stdout).hexdigest() != binary_hash:
            raise RuntimeError('package k9s binary differs from staged binary')
        if not unchanged():
            raise RuntimeError('qualification source changed before final receipt')
        report.update(result='PASS', package_path=str(package), package_sha256=sha(package),
                      binary_path=str(binary), binary_sha256=binary_hash,
                      package_payload='PASS')
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    save()
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(report['result'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
