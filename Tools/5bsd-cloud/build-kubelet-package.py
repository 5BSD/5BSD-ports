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

CADVISOR_TESTS = {
    'TestFreeBSDTopologyValidation', 'TestFreeBSDTopologyCPUList',
    'TestFreeBSDTopologyObservationAndCapacity', 'TestFreeBSDTopologyMountIdentity',
    'TestFreeBSDTopologyBoundedRead', 'TestFreeBSDTopologyPhysicalReadGate',
}
POLICY_TESTS = {
    'TestFreeBSDResourcePolicies', 'TestSetFreeBSDCPUAffinity',
    'TestFreeBSDStaticCPUAdmissionToJailAffinity',
}
POLICY_TEST_PATTERN = '(TestFreeBSDResourcePolicies|TestSetFreeBSDCPUAffinity|TestFreeBSDStaticCPUAdmissionToJailAffinity)'


def policy_test_flag():
    """Escape regex metacharacters that the ports recipe leaves unquoted."""
    return r'-run=\(TestFreeBSDResourcePolicies\|TestSetFreeBSDCPUAffinity\|TestFreeBSDStaticCPUAdmissionToJailAffinity\)'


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
             ('stage', 'stage', None, None), ('check-plist', 'check-plist', None, None),
             ('package', 'package', None, None)]
    save()
    try:
        for label, target, package, required in steps:
            guard()
            extra = []
            if package:
                flags = '-json -buildvcs=false -mod=vendor -count=1 -p='+str(cpus)
                if label == 'test-cm-policy':
                    flags += ' '+policy_test_flag()
                extra = ['GO_TESTTARGET='+package, 'GO_TESTFLAGS='+flags]
            command = ['nice', '-n', '20', *base, *extra, target]
            report['commands'].append(command)
            save()
            logpath = work/(label+'.log')
            with logpath.open('wb') as log:
                subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
            guard()
            if package:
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
