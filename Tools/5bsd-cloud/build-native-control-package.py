#!/usr/bin/env python3.12
"""Build one native control-plane package; external heavy-build lock required.

No host installation, guest execution, dependency closure or runtime proof.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

PACKAGES = {
    'control-plane': ('sysutils/kubernetes-control-plane',
                      ('kube-apiserver', 'kube-controller-manager', 'kube-scheduler')),
    'etcd': ('devel/etcd36', ('etcd', 'etcdctl', 'etcdutl')),
}
PACKAGE_NAMES = {'control-plane': 'kubernetes-control-plane', 'etcd': 'coreos-etcd36'}
GO_ROOT = Path('/usr/local/go126')
GO_FILES = ('bin/go', 'pkg/tool/freebsd_amd64/compile',
            'pkg/tool/freebsd_amd64/link', 'pkg/tool/freebsd_amd64/asm')


def toolchain_inputs(root=GO_ROOT):
    result = {}
    for name in GO_FILES:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('missing or indirect Go toolchain file: ' + str(path))
        result[str(path)] = sha(path)
    return result


def package_identity(package, name, origin, version, abi):
    data = subprocess.check_output(['tar', '-xOf', str(package), '+COMPACT_MANIFEST'])
    manifest = json.loads(data)
    expected = {'name': name, 'origin': origin, 'version': version, 'abi': abi,
                'prefix': '/usr/local'}
    if not isinstance(manifest, dict) or any(manifest.get(k) != v for k, v in expected.items()):
        raise ValueError('package manifest identity, ABI or prefix mismatch')
    return expected


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs(port):
    paths = []
    for path in port.iterdir():
        if path.is_symlink():
            raise ValueError('symlink in port inputs')
        if path.name in ('.git', 'work'):
            continue
        if path.is_dir():
            if path.name != 'files':
                raise ValueError('unexpected port input directory')
            for child in path.rglob('*'):
                if child.is_symlink() or not child.is_file():
                    raise ValueError('non-regular port patch input')
                paths.append(child)
        elif path.is_file():
            paths.append(path)
        else:
            raise ValueError('special port input')
    return {str(p.relative_to(port)): sha(p) for p in sorted(paths)}


def revision(port):
    found = re.findall(r'^PORTREVISION\s*=\s*([0-9]+)\s*$',
                       (port / 'Makefile').read_text(), re.MULTILINE)
    if len(found) != 1:
        raise ValueError('exactly one literal PORTREVISION required')
    return int(found[0])


def checked_payload(package, stage, binaries):
    result = {}
    for name in binaries:
        expected = sha(stage / 'usr/local/bin' / name)
        actual = hashlib.sha256(subprocess.check_output(
            ['tar', '-xOf', str(package), '/usr/local/bin/' + name])).hexdigest()
        if actual != expected:
            raise ValueError('package binary differs from staged binary: ' + name)
        result[name] = expected
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--package', choices=PACKAGES, required=True)
    parser.add_argument('--expected-portrevision', type=int, required=True)
    parser.add_argument('--expected-version', required=True,
                        help='reviewed exact pkg version including PORTREVISION')
    parser.add_argument('--expected-abi', required=True,
                        help='reviewed exact package ABI')
    args = parser.parse_args()
    ports, work = args.ports.resolve(), args.work.resolve()
    port = ports / PACKAGES[args.package][0]
    if not all(p.is_relative_to('/usr/obj') for p in (ports, work)):
        parser.error('ports and work must be under /usr/obj')
    if work.exists() or not (port / 'Makefile').is_file():
        parser.error('existing port and new work directory required')
    before = inputs(port)
    if revision(port) != args.expected_portrevision:
        parser.error('port revision differs from reviewed revision')
    builder = Path(__file__).resolve()
    builder_hash = sha(builder)
    compiler_inputs = toolchain_inputs()
    go_version = subprocess.check_output([str(GO_ROOT / 'bin/go'), 'version'], text=True).strip()
    if not re.fullmatch(r'go version go1\.26\.[0-9]+ freebsd/amd64', go_version):
        parser.error('expected native Go 1.26 compiler')
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    if cpus < 1:
        parser.error('invalid logical CPU count')
    os.umask(0o077)
    work.mkdir()
    shutil.copyfile(builder, work / 'builder.py')
    report = {'result': 'RUNNING', 'scope': 'fresh package build and staged binary payload verification only; no tests, guest, dependency closure or runtime qualification',
              'port_inputs': before, 'builder_sha256': builder_hash,
              'inputs_sha256': compiler_inputs, 'go_version': go_version,
              'portrevision': args.expected_portrevision, 'logical_cpus': cpus, 'commands': []}

    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')

    def guard():
        if inputs(port) != before or sha(builder) != builder_hash or toolchain_inputs() != compiler_inputs:
            raise RuntimeError('port, builder or pinned Go tool inputs changed during build')

    base = ['nice', '-n', '20', 'make', '-C', str(port),
            'WRKDIRPREFIX=' + str(work / 'workdirs'), 'DEFAULT_VERSIONS=go=1.26',
            'GO_CMD=' + str(GO_ROOT / 'bin/go'),
            'NO_DEPENDS=yes', 'BATCH=yes', 'PORT_DBDIR=' + str(work / 'options'),
            'MAKE_JOBS_NUMBER=' + str(cpus)]
    env = dict(os.environ, INSTALL_AS_USER='true', GOTOOLCHAIN='local', GOMAXPROCS=str(cpus),
               GOROOT=str(GO_ROOT))
    save()
    try:
        for target in ('checksum', 'patch', 'build', 'stage', 'check-plist', 'package'):
            guard()
            command = base + [target]
            report['commands'].append(command)
            save()
            with (work / (target + '.log')).open('wb') as log:
                subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
            guard()
            report[target] = 'PASS'
            save()
        wrkdir = work / 'workdirs' / str(port).lstrip('/') / 'work'
        packages = list((wrkdir / 'pkg').glob('*.pkg'))
        if len(packages) != 1:
            raise ValueError('expected exactly one package')
        package = packages[0]
        identity = package_identity(package, PACKAGE_NAMES[args.package],
                                    PACKAGES[args.package][0], args.expected_version,
                                    args.expected_abi)
        payload = checked_payload(package, wrkdir / 'stage', PACKAGES[args.package][1])
        guard()
        report.update(result='PASS', package_path=str(package), package_sha256=sha(package),
                      binary_sha256=payload, package_payload='PASS', package_identity=identity)
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    save()
    print(json.dumps(report, indent=2))
    return int(report['result'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
