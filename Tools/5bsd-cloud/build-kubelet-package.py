#!/usr/bin/env python3.12
"""Qualify a fresh kubelet package and native topology/policy Go tests.

Run under external lockf -k /usr/obj/5BSD-heavy-build.lock only after timed guest
tests finish. Uses installed build dependencies; never installs on the host.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

CADVISOR_TESTS = {
    'TestFreeBSDTopologyValidation', 'TestFreeBSDTopologyCPUList',
    'TestFreeBSDTopologyObservationAndCapacity', 'TestFreeBSDTopologyMountIdentity',
    'TestFreeBSDTopologyBoundedRead', 'TestFreeBSDTopologyPhysicalReadGate',
}
# TestFreeBSDStaticCPUAdmissionToJailAffinity is staged for E5 (see
# kubernetes-enforcement-plan-2026-12-05.md): until then the port refuses
# reservedSystemCPUs and the static CPU policy, which
# TestFreeBSDResourcePolicies asserts. Restore it to this list at E5.
POLICY_TESTS = {
    'TestFreeBSDResourcePolicies', 'TestSetFreeBSDCPUAffinity',
}
POLICY_TEST_PATTERN = '(TestFreeBSDResourcePolicies|TestSetFreeBSDCPUAffinity)'
# The cm subtree gate excludes the same staged E5 test (enforcement plan
# 2026-12-05, line 48); restore it, and drop this skip, at E5. Any other
# skipped test in the subtree fails the gate.
SUBTREE_SKIP_PATTERN = '^TestFreeBSDStaticCPUAdmissionToJailAffinity$'


GO_BIN = '/usr/local/bin/go126'


def go_test_command(package, cpus, run=None, serial=False, skip=None):
    """Direct `go test` argv: the port's do-test runs only fixed packages and
    filters, so the gates that need other packages invoke Go themselves."""
    parallel = ['-p=1', '-parallel=1'] if serial else ['-p='+str(cpus)]
    return ['nice', '-n', '20', GO_BIN, 'test', '-json', '-buildvcs=false',
            '-mod=vendor', '-count=1', *parallel, *(['-run', run] if run else []),
            *(['-skip', skip] if skip else []), package]


def go_test_env(env, wrkdir, tmpdir, cpus):
    return dict(env, HOME=str(wrkdir), TMPDIR=tmpdir, GOTMPDIR=tmpdir,
                GOCACHE=str(wrkdir/'.cache/go-build'), GOMAXPROCS=str(cpus),
                GOTOOLCHAIN='local', GOPROXY='off', CGO_ENABLED='1',
                CGO_CFLAGS='-I/usr/local/include', CGO_LDFLAGS='-L/usr/local/lib')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs(port):
    paths = [p for p in port.iterdir() if p.is_file()]
    paths += [p for p in (port/'files').rglob('*') if p.is_file()]
    return {str(p.relative_to(port)): sha(p) for p in sorted(paths)}


def port_revision(port):
    values = re.findall(r'^PORTREVISION\s*=\s*([0-9]+)\s*$',
                        (port/'Makefile').read_text(), re.MULTILINE)
    if len(values) != 1:
        raise ValueError('expected one literal PORTREVISION')
    return int(values[0])


def verify_go_tests(log, package, required):
    """Require actual named test PASS and final package PASS, never zero-test green."""
    events = []
    for line in log.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(event, dict) and event.get('Package') == package:
            events.append(event)
    terminal = [e for e in events if e.get('Action') in ('pass', 'fail', 'skip')]
    if any(e['Action'] in ('fail', 'skip') for e in terminal):
        raise ValueError('Go tests failed or skipped in '+package)
    passed = {e['Test'] for e in terminal if e.get('Test') and e['Action'] == 'pass'}
    started = {e['Test'] for e in events if e.get('Test') and e.get('Action') == 'run'}
    missing = required - (passed & started)
    packages = [e for e in terminal if not e.get('Test')]
    if missing or len(packages) != 1 or packages[0]['Action'] != 'pass':
        raise ValueError('missing test/package completion: '+','.join(sorted(missing)))
    if started - passed:
        raise ValueError('started tests lack PASS: '+','.join(sorted(started-passed)))
    return sorted(passed)


def verify_go_subtree(log, prefix, allowed_skips=frozenset()):
    """Require completed packages; any skipped test outside allowed_skips fails."""
    base = prefix.rstrip('/')
    events = []
    for line in log.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(event, dict) and isinstance(event.get('Package'), str):
            events.append(event)
    relevant = [event for event in events
                if event['Package'] == base or event['Package'].startswith(base+'/')]
    package_passes = {event['Package'] for event in relevant
                      if event.get('Action') == 'pass' and not event.get('Test')}
    if not package_passes or any(event.get('Action') == 'fail' for event in relevant):
        raise ValueError('subtree package failure or no completed packages')
    if any(event.get('Package') == '.' and event.get('Action') == 'fail' for event in events):
        raise ValueError('Go subtree setup/build failed')
    unexpected = sorted({event['Package']+'.'+event['Test'] for event in relevant
                         if event.get('Action') == 'skip' and event.get('Test')
                         and event['Test'] not in allowed_skips})
    if unexpected:
        raise ValueError('unexpected skipped tests in subtree: '+','.join(unexpected))
    return {'passed_packages': sorted(package_passes),
            'skipped_packages': sorted({event['Package'] for event in relevant
                                        if event.get('Action') == 'skip' and not event.get('Test')}),
            'skipped_tests': sorted({event['Test'] for event in relevant
                                     if event.get('Action') == 'skip' and event.get('Test')})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--expected-portrevision', type=int, required=True,
                        help='explicit reviewed revision; candidate 6 is not promoted 7')
    args = parser.parse_args()
    ports, work = args.ports.resolve(), args.work.resolve()
    if not all(p.is_relative_to('/usr/obj') for p in (ports, work)):
        parser.error('ports and work must be under /usr/obj')
    port = ports/'sysutils/kubelet'
    if work.exists() or not (port/'Makefile').is_file():
        parser.error('existing kubelet port and new work directory required')
    revision = port_revision(port)
    if revision != args.expected_portrevision:
        parser.error('port revision differs from explicitly reviewed revision')
    before = inputs(port)
    builder_hash = sha(Path(__file__))
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    if cpus < 1:
        parser.error('invalid logical CPU count')
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work/'builder.py')
    report = {'result': 'RUNNING', 'scope': 'Kubelet package; complete cadvisor package and FreeBSD static CPU policy/CRI-affinity tests; no live exclusive allocation, fractional CPU quota or conformance proof',
              'port_inputs': before, 'builder_sha256': builder_hash,
              'portrevision': revision, 'expected_portrevision': args.expected_portrevision,
              'logical_cpus': cpus, 'commands': [], 'tests': {}}

    def save():
        (work/'result.json').write_text(json.dumps(report, indent=2)+'\n')

    def guard():
        if inputs(port) != before or sha(Path(__file__)) != builder_hash:
            raise RuntimeError('port or builder inputs changed during qualification')

    env = dict(os.environ, INSTALL_AS_USER='true', GOTOOLCHAIN='local', GOMAXPROCS=str(cpus))
    base = ['make', '-C', str(port), 'WRKDIRPREFIX='+str(work/'workdirs'),
            'DEFAULT_VERSIONS=go=1.26', 'NO_DEPENDS=yes', 'BATCH=yes',
            'PORT_DBDIR='+str(work/'options'), 'MAKE_JOBS_NUMBER='+str(cpus)]
    steps = [('checksum', 'checksum', None, None), ('patch', 'patch', None, None),
             ('test-cadvisor', 'test', './pkg/kubelet/cadvisor', CADVISOR_TESTS),
             ('test-cm-policy', 'test', './pkg/kubelet/cm', POLICY_TESTS),
             ('test-cm-subtree', 'test', './pkg/kubelet/cm/...', None),
             ('stage', 'stage', None, None), ('check-plist', 'check-plist', None, None),
             ('package', 'package', None, None)]
    save()
    try:
        for label, target, package, required in steps:
            guard()
            test_env = env
            test_cwd = None
            test_tmp = None
            if package:
                wrkdir = work/'workdirs'/str(port).lstrip('/')/'work'
                roots = list(wrkdir.glob('kubernetes-*/go.mod'))
                if len(roots) != 1:
                    raise RuntimeError('expected one patched kubelet source tree')
                test_cwd = roots[0].parent
                test_tmp = tempfile.TemporaryDirectory(prefix='kcm-')
                test_env = go_test_env(env, wrkdir, test_tmp.name, cpus)
                command = go_test_command(
                    package, cpus,
                    run=POLICY_TEST_PATTERN if label == 'test-cm-policy' else None,
                    serial=label == 'test-cm-subtree',
                    skip=SUBTREE_SKIP_PATTERN if label == 'test-cm-subtree' else None)
            else:
                command = ['nice', '-n', '20', *base, target]
            report['commands'].append(command)
            save()
            logpath = work/(label+'.log')
            try:
                with logpath.open('wb') as log:
                    subprocess.run(command, cwd=test_cwd, env=test_env,
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
            finally:
                if test_tmp is not None:
                    test_tmp.cleanup()
            guard()
            if package:
                if label == 'test-cm-subtree':
                    report['tests'][label] = verify_go_subtree(
                        logpath.read_text(), 'k8s.io/kubernetes/pkg/kubelet/cm/')
                else:
                    full_package = 'k8s.io/kubernetes/'+package.removeprefix('./')
                    passed = verify_go_tests(logpath.read_text(), full_package, required)
                    report['tests'][label] = {'package': full_package, 'required': sorted(required), 'passed': passed}
            report[label] = 'PASS'
            save()
        guard()
        wrkdir = work/'workdirs'/str(port).lstrip('/')/'work'
        packages = list((wrkdir/'pkg').glob('*.pkg'))
        if len(packages) != 1:
            raise RuntimeError('expected one package')
        package = packages[0]
        binary = wrkdir/'stage/usr/local/bin/kubelet'
        binary_hash = sha(binary)
        payload_hash = hashlib.sha256(subprocess.check_output(
            ['tar', '-xOf', str(package), '/usr/local/bin/kubelet'])).hexdigest()
        if payload_hash != binary_hash:
            raise RuntimeError('package binary differs from staged binary')
        report.update(result='PASS', package_path=str(package), package_sha256=sha(package),
                      binary_path=str(binary), binary_sha256=binary_hash, package_payload='PASS')
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    save()
    print(json.dumps(report, indent=2))
    return int(report['result'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
