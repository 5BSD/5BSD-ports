#!/usr/bin/env python3.12
"""Build and test a fresh minikube port, retaining package provenance.

Run under the external /usr/obj/5BSD-heavy-build.lock after timed guest tests.
Uses installed build dependencies; never installs a package on the host.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess


QEMU_PACKAGE = "k8s.io/minikube/pkg/drivers/qemu"
QEMU_REGISTRY_PACKAGE = "k8s.io/minikube/pkg/minikube/registry/drvs/qemu2"
DRIVER_PACKAGE = "k8s.io/minikube/pkg/minikube/driver"
REQUIRED = {
    QEMU_PACKAGE: {"TestBuiltinNetworkArgumentsLoopback", "TestSocketVMNetNetworkArgumentsUnchanged", "TestUnknownNetworkArgumentsRejected"},
    DRIVER_PACKAGE: set(),
    QEMU_REGISTRY_PACKAGE: {"TestQEMUFirmwareCustomPath", "TestFreeBSDFirmwareArchitectures", "TestQEMUFirmwareNativeDefault", "TestQEMUFirmwareStatus"},
}


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs(port):
    paths = [p for p in port.iterdir() if p.is_file()]
    paths += [p for p in (port/'files').rglob('*') if p.is_file()]
    return {str(p.relative_to(port)): sha(p) for p in sorted(paths)}


def port_revision(port):
    values = re.findall(r'^PORTREVISION\s*=\s*([0-9]+)\s*$', (port/'Makefile').read_text(), re.MULTILINE)
    if len(values) != 1: raise ValueError('one literal PORTREVISION required')
    return int(values[0])


def validate_candidate_revision(port, expected):
    revision = port_revision(port)
    if revision != expected or revision != 22:
        raise ValueError('minikube package qualification requires explicit candidate PORTREVISION 22')
    return revision


def verify_go_tests(log):
    states = {pkg: {"started": set(), "passed": set(), "start": False, "done": False} for pkg in REQUIRED}
    for line in log.splitlines():
        if not line.lstrip().startswith('{'): continue  # ports make command/banner
        try: event = json.loads(line)
        except ValueError: raise ValueError('malformed Go JSON evidence')
        if not isinstance(event, dict): raise ValueError('invalid Go event')
        pkg, action, test = event.get('Package'), event.get('Action'), event.get('Test')
        if action in ('fail', 'skip'): raise ValueError('Go failure or skip')
        if pkg not in states: continue
        state = states[pkg]
        if state['done']: raise ValueError('event after package completion')
        if not test and action == 'start':
            if state['start']: raise ValueError('duplicate package start')
            state['start'] = True
        elif not state['start']: raise ValueError('event before package start')
        elif test and action == 'run':
            if test in state['started']: raise ValueError('duplicate test start')
            state['started'].add(test)
        elif test and action == 'pass':
            if test not in state['started'] or test in state['passed']: raise ValueError('invalid test completion')
            state['passed'].add(test)
        elif not test and action == 'pass':
            if not state['passed'] or state['started'] != state['passed']: raise ValueError('empty or incomplete package')
            state['done'] = True
    for pkg, state in states.items():
        if not state['done'] or not REQUIRED[pkg] <= state['passed']:
            raise ValueError('missing named tests or package completion: '+pkg)
    return {pkg: sorted(state['passed']) for pkg, state in states.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--expected-portrevision', type=int, required=True, help='Explicit reviewed candidate revision; never a deployment default')
    parser.add_argument('--go-bindata', type=Path, required=True, help='Existing verified staged asset generator under /usr/obj')
    parser.add_argument('--go-bindata-sha256', required=True)
    args = parser.parse_args()
    ports, work = args.ports.resolve(), args.work.resolve()
    if not all(p.is_relative_to('/usr/obj') for p in (ports, work)):
        parser.error('ports and work must be under /usr/obj')
    port = ports/'sysutils/minikube'
    if work.exists() or not (port/'Makefile').is_file():
        parser.error('existing minikube port and new work directory required')
    try: revision = validate_candidate_revision(port, args.expected_portrevision)
    except ValueError as error: parser.error(str(error))
    bindata = args.go_bindata.resolve()
    if not bindata.is_relative_to('/usr/obj') or not bindata.is_file() or not os.access(bindata, os.X_OK) or sha(bindata) != args.go_bindata_sha256:
        parser.error('verified executable go-bindata under /usr/obj required')
    before = inputs(port)
    builder_hash = sha(Path(__file__))
    framework = {str(path): sha(path) for path in (ports/'Mk/Uses/go.mk', ports/'Mk/bsd.port.mk')}
    framework[str(bindata)] = args.go_bindata_sha256
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work/'builder.py')
    report = {'result': 'RUNNING', 'scope': 'Fresh minikube package and complete QEMU and driver Go package tests; no VM or Kubernetes conformance',
              'port_inputs': before, 'builder_sha256': builder_hash, 'framework_sha256': framework,
              'go_bindata': {'path': str(bindata), 'sha256': args.go_bindata_sha256},
              'portrevision': revision, 'expected_portrevision': args.expected_portrevision,
              'required_tests': {pkg: sorted(names) for pkg, names in REQUIRED.items()}, 'live_qualified': False,
              'logical_cpus': cpus, 'test_packages': ['./pkg/drivers/qemu', './pkg/minikube/driver', './pkg/minikube/registry/drvs/qemu2'], 'commands': []}

    def save():
        (work/'result.json').write_text(json.dumps(report, indent=2)+'\n')

    env = dict(os.environ, INSTALL_AS_USER='true', GOTOOLCHAIN='local', GOMAXPROCS=str(cpus))
    base = ['make', '-C', str(port), 'WRKDIRPREFIX='+str(work/'workdirs'),
            'DEFAULT_VERSIONS=go=1.26', 'NO_DEPENDS=yes', 'BATCH=yes',
            'PORT_DBDIR='+str(work/'options'), 'MAKE_JOBS_NUMBER='+str(cpus),
            'GO_BINDATA='+str(bindata),
            'GO_TESTTARGET=./pkg/drivers/qemu ./pkg/minikube/driver ./pkg/minikube/registry/drvs/qemu2',
            'GO_TESTFLAGS=-json -buildvcs=false -mod=vendor -count=1 -p='+str(cpus)]
    save()
    try:
        for target in ('checksum', 'patch', 'build', 'test', 'stage', 'check-plist', 'package'):
            if inputs(port) != before or sha(Path(__file__)) != builder_hash or any(sha(Path(path)) != digest for path,digest in framework.items()):
                raise RuntimeError('port inputs changed during qualification')
            if target == 'test':
                for label, query in [('test-command', ['-n', 'do-test']), ('go-environment', ['-V', 'GO_CMD', '-V', 'GO_ENV', '-V', 'GO_WRKSRC', '-V', 'GO_TESTFLAGS', '-V', 'GO_TESTTARGET'])]:
                    command = ['nice', '-n', '20', *base, *query]
                    report['commands'].append(command)
                    save()
                    with (work/(label+'.log')).open('wb') as log:
                        completed = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT)
                    (work/(label+'-exit-status')).write_text(str(completed.returncode)+'\n')
                    if completed.returncode: raise RuntimeError(label+' failed')
            command = ['nice', '-n', '20', *base, target]
            report['commands'].append(command)
            save()
            with (work/(target+'.log')).open('wb') as log:
                completed = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT)
            (work/(target+'-exit-status')).write_text(str(completed.returncode)+'\n')
            if completed.returncode:
                raise RuntimeError(target+' exited '+str(completed.returncode))
            if inputs(port) != before or sha(Path(__file__)) != builder_hash or any(sha(Path(path)) != digest for path,digest in framework.items()):
                raise RuntimeError('qualification inputs changed during step')
            if target == 'test':
                report['tests'] = {'required': {pkg: sorted(names) for pkg, names in REQUIRED.items()},
                                   'passed': verify_go_tests((work/'test.log').read_text()),
                                   'log_sha256': sha(work/'test.log')}
            report[target] = 'PASS'
            save()
        if inputs(port) != before or sha(Path(__file__)) != builder_hash or any(sha(Path(path)) != digest for path,digest in framework.items()):
            raise RuntimeError('port inputs changed during qualification')
        wrkdir = work/'workdirs'/str(port).lstrip('/')/'work'
        packages = list((wrkdir/'pkg').glob('*.pkg'))
        if len(packages) != 1:
            raise RuntimeError('expected one package')
        package = packages[0]
        binary = wrkdir/'stage/usr/local/bin/minikube'
        binary_hash = sha(binary)
        command = ['tar', '-xOf', str(package), '/usr/local/bin/minikube']
        report['commands'].append(command)
        save()
        with (work/'payload-stderr.log').open('wb') as log:
            payload = subprocess.run(command, stdout=subprocess.PIPE, stderr=log)
        (work/'payload-exit-status').write_text(str(payload.returncode)+'\n')
        if payload.returncode: raise RuntimeError('package payload extraction failed')
        payload_hash = hashlib.sha256(payload.stdout).hexdigest()
        if payload_hash != binary_hash:
            raise RuntimeError('package binary differs from staged binary')
        if inputs(port) != before or sha(Path(__file__)) != builder_hash or any(sha(Path(path)) != digest for path,digest in framework.items()):
            raise RuntimeError('qualification inputs changed before publication of result')
        report.update(result='PASS', package_path=str(package), package_sha256=sha(package),
                      binary_path=str(binary), binary_sha256=binary_hash,
                      package_payload='PASS')
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    save()
    print(json.dumps(report, indent=2))
    return int(report['result'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
