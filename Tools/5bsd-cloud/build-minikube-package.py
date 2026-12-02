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
    QEMU_PACKAGE: {"TestBuiltinNetworkArgumentsLoopback", "TestForwardPortRange", "TestForwardPortSelection", "TestSocketVMNetNetworkArgumentsUnchanged", "TestUnknownNetworkArgumentsRejected", "TestPIDFileRunning", "TestQMPUnix", "TestGetStateQMPUnix", "TestGetStateInjected"},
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


def offline_inventory(root):
    if root.is_symlink() or not root.is_dir(): raise ValueError('offline inputs must be a real directory')
    result = {}
    for p in sorted(root.rglob('*')):
        if p.is_symlink(): raise ValueError('offline inputs cannot contain symlinks: '+str(p))
        if p.is_file(): result[str(p.relative_to(root))] = sha(p)
        elif not p.is_dir(): raise ValueError('unsupported offline input: '+str(p))
    if not result: raise ValueError('offline inputs empty')
    return result


def validate_offline(root):
    inv = offline_inventory(root)
    prefix = 'go/sysutils_minikube/minikube-v1.37.0/'
    required = {'v1.37.0.mod': '044f7efc8fbb113df28249c013f2eeb668d6bb66ba5af093a20a0401e5bc6665',
                'v1.37.0.zip': 'ee1a796fbf50005b506877b53f3789361c444d4a45402206feb1a8eef90c8b21'}
    for name,digest in required.items():
        if inv.get(prefix+name) != digest: raise ValueError('offline distribution mismatch: '+name)
    if not any(k.startswith('go/sysutils_minikube/pkg/mod/cache/download/') and k.endswith('.zip') for k in inv):
        raise ValueError('offline module proxy cache missing')
    return inv


def verify_offline_manifest(root, manifest, expected_sha256):
    if manifest.is_symlink() or not manifest.is_file() or sha(manifest) != expected_sha256:
        raise ValueError('offline manifest digest mismatch')
    expected = json.loads(manifest.read_text())
    actual = validate_offline(root)
    if not isinstance(expected, dict) or expected != actual:
        raise ValueError('offline input differs from pinned manifest')
    return actual


def offline_make_args(distdir):
    proxy = distdir/'go/sysutils_minikube/pkg/mod/cache/download'
    return ['DISTDIR='+str(distdir), 'GO_GOPROXY=file://'+str(proxy),
            'GO_GOSUMDB=off', 'FETCH_CMD=/usr/bin/false']


def port_revision(port):
    values = re.findall(r'^PORTREVISION\s*=\s*([0-9]+)\s*$', (port/'Makefile').read_text(), re.MULTILINE)
    if len(values) != 1: raise ValueError('one literal PORTREVISION required')
    return int(values[0])


def validate_candidate_revision(port, expected):
    revision = port_revision(port)
    if revision != expected:
        raise ValueError('minikube PORTREVISION differs from the explicitly reviewed candidate')
    return revision


def validate_go_bindata_override(port):
    makefile = (Path(port)/'Makefile').read_text()
    if (not re.search(r'^GO_BINDATA\?=\s+\$\{LOCALBASE\}/bin/go-bindata\s*$', makefile, re.MULTILINE)
            or makefile.count('${GO_BINDATA}') != 2):
        raise ValueError('minikube port must expose and use GO_BINDATA for offline staged builds')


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
    parser.add_argument('--offline-input', type=Path, required=True, help='Pinned complete distfiles and Go download proxy seed under /usr/obj')
    parser.add_argument('--offline-inventory', type=Path, required=True)
    parser.add_argument('--offline-inventory-sha256', required=True)
    parser.add_argument('--expected-portrevision', type=int, required=True, help='Explicit reviewed candidate revision; never a deployment default')
    parser.add_argument('--go-bindata', type=Path, required=True, help='Existing verified staged asset generator under /usr/obj')
    parser.add_argument('--go-bindata-sha256', required=True)
    args = parser.parse_args()
    if args.offline_input.is_symlink(): parser.error('offline input cannot be a symlink')
    ports, work, offline = args.ports.resolve(), args.work.resolve(), args.offline_input.resolve()
    if not all(p.is_relative_to('/usr/obj') for p in (ports, work, offline)):
        parser.error('ports and work must be under /usr/obj')
    if offline.is_relative_to(work) or work.is_relative_to(offline): parser.error('offline inputs and work must be separate')
    port = ports/'sysutils/minikube'
    if work.exists() or not (port/'Makefile').is_file():
        parser.error('existing minikube port and new work directory required')
    try:
        revision = validate_candidate_revision(port, args.expected_portrevision)
        validate_go_bindata_override(port)
    except ValueError as error: parser.error(str(error))
    bindata = args.go_bindata.resolve()
    if not bindata.is_relative_to('/usr/obj') or not bindata.is_file() or not os.access(bindata, os.X_OK) or sha(bindata) != args.go_bindata_sha256:
        parser.error('verified executable go-bindata under /usr/obj required')
    inventory = args.offline_inventory
    if inventory.is_symlink() or not inventory.resolve().is_relative_to('/usr/obj') or not re.fullmatch(r'[0-9a-f]{64}', args.offline_inventory_sha256): parser.error('pinned offline inventory under /usr/obj required')
    inventory = inventory.resolve()
    try: offline_before = verify_offline_manifest(offline, inventory, args.offline_inventory_sha256)
    except ValueError as error: parser.error(str(error))
    before = inputs(port)
    builder_hash = sha(Path(__file__))
    framework = offline_inventory(ports/'Mk')
    framework[str(bindata)] = args.go_bindata_sha256
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(__file__, work/'builder.py')
    distdir = work/'distfiles'
    report = {'result': 'RUNNING', 'scope': 'Fresh minikube package and complete QEMU and driver Go package tests; no VM or Kubernetes conformance',
              'port_inputs': before, 'builder_sha256': builder_hash, 'framework_sha256': framework,
              'offline_input': str(offline), 'offline_inventory_path': str(inventory), 'offline_inventory_sha256': args.offline_inventory_sha256, 'offline_inventory': offline_before,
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
            'GO_BINDATA='+str(bindata), *offline_make_args(distdir),
            'GO_TESTTARGET=./pkg/drivers/qemu ./pkg/minikube/driver ./pkg/minikube/registry/drvs/qemu2',
            'GO_TESTFLAGS=-json -buildvcs=false -mod=vendor -count=1 -p='+str(cpus)]
    save()
    try:
        shutil.copytree(offline, distdir, symlinks=False)
        if offline_inventory(distdir) != offline_before or verify_offline_manifest(offline, inventory, args.offline_inventory_sha256) != offline_before:
            raise RuntimeError('offline input changed while copying')
        report['offline_copy'] = 'PASS'
        save()
        for target in ('checksum', 'patch', 'build', 'test', 'stage', 'check-plist', 'package'):
            if verify_offline_manifest(offline, inventory, args.offline_inventory_sha256) != offline_before or inputs(port) != before or sha(Path(__file__)) != builder_hash or offline_inventory(ports/'Mk') != {k: v for k, v in framework.items() if k != str(bindata)} or sha(bindata) != args.go_bindata_sha256:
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
            if verify_offline_manifest(offline, inventory, args.offline_inventory_sha256) != offline_before or inputs(port) != before or sha(Path(__file__)) != builder_hash or offline_inventory(ports/'Mk') != {k: v for k, v in framework.items() if k != str(bindata)} or sha(bindata) != args.go_bindata_sha256:
                raise RuntimeError('qualification inputs changed during step')
            if target == 'test':
                report['tests'] = {'required': {pkg: sorted(names) for pkg, names in REQUIRED.items()},
                                   'passed': verify_go_tests((work/'test.log').read_text()),
                                   'log_sha256': sha(work/'test.log')}
            report[target] = 'PASS'
            save()
        if verify_offline_manifest(offline, inventory, args.offline_inventory_sha256) != offline_before or inputs(port) != before or sha(Path(__file__)) != builder_hash or offline_inventory(ports/'Mk') != {k: v for k, v in framework.items() if k != str(bindata)} or sha(bindata) != args.go_bindata_sha256:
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
        if verify_offline_manifest(offline, inventory, args.offline_inventory_sha256) != offline_before or inputs(port) != before or sha(Path(__file__)) != builder_hash or offline_inventory(ports/'Mk') != {k: v for k, v in framework.items() if k != str(bindata)} or sha(bindata) != args.go_bindata_sha256:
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
