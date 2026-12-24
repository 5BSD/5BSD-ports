#!/usr/bin/env python3.12
"""Build and qualify the maintained conmon port without installing it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from worker_package_build_provenance import port_inputs


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


GATE_FILES = (
    'test-conmon-pid-map.py', 'conmon-pid-map-test.c',
    'conmon-pid-dispatch-test.c', 'test-conmon-terminal.py',
    'conmon-exit-runtime.py', 'conmon-backpressure-runtime.py',
    'conmon-attach-runtime.py',
)

def gate_pins(directory):
    return {name: (sha(directory / name), (directory / name).stat().st_mode & 0o777)
            for name in GATE_FILES}

def verify_gates(tools, snapshot, pins):
    if set(pins) != set(GATE_FILES) or gate_pins(tools) != pins or gate_pins(snapshot) != pins:
        raise ValueError('conmon regression test inputs changed')

def source_pins(src):
    pins = {}
    for path in sorted((src / 'src').rglob('*')):
        if path.is_symlink():
            raise ValueError('symlink in source tree: ' + str(path))
        if path.is_file() and path.suffix in ('.c', '.h'):
            pins[str(path.relative_to(src))] = sha(path)
    if not pins or 'src/ctr_exit.c' not in pins or 'src/pid_map.h' not in pins:
        raise ValueError('missing conmon source inputs')
    return pins

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    args = parser.parse_args(argv)
    ports, work = args.ports.resolve(), args.work.resolve()
    root = Path(__file__).resolve().parents[2]
    port = root / 'sysutils/conmon'
    if (not ports.is_relative_to('/usr/obj') or not work.is_relative_to('/usr/obj')
            or work.exists() or not port.is_relative_to('/usr/obj')):
        parser.error('ports, source and new work paths must be under /usr/obj')
    inputs = port_inputs(port)
    cpus = int(subprocess.check_output(['/sbin/sysctl', '-n', 'hw.ncpu'], text=True))
    if cpus < 1:
        parser.error('invalid logical CPU count')
    os.umask(0o077)
    work.mkdir(parents=True)
    (work / 'options').mkdir()
    tools = root / 'Tools/5bsd-cloud'
    gate_dir = work / 'test-gates'
    gate_dir.mkdir()
    gate_hashes = gate_pins(tools)
    for name in GATE_FILES:
        shutil.copy2(tools / name, gate_dir / name)
    verify_gates(tools, gate_dir, gate_hashes)
    retained_builder = work / 'builder.py'
    shutil.copyfile(Path(__file__), retained_builder)
    env = dict(os.environ, PATH='/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin',
               HOME=str(work), INSTALL_AS_USER='true', LC_ALL='C',
               GOTOOLCHAIN='local', GOPROXY='off', GOSUMDB='off')
    base = ['make', '-C', str(port), 'PORTSDIR=' + str(ports),
            '__MAKE_CONF=/dev/null', 'DISTDIR=' + str(ports / 'distfiles'),
            'FETCH_CMD=/usr/bin/false', 'WRKDIRPREFIX=' + str(work / 'workdirs'),
            'PACKAGES=' + str(work / 'packages'), 'PORT_DBDIR=' + str(work / 'options'),
            'DEFAULT_VERSIONS=go=1.26', 'BATCH=yes', 'NO_DEPENDS=yes',
            'MAKE_JOBS_NUMBER=' + str(cpus)]
    report = {'result': 'RUNNING',
              'scope': 'current-port conmon source-bound package build; guest runtime separate',
              'port_inputs': inputs, 'builder_sha256': sha(retained_builder),
              'logical_cpus': cpus, 'gate_inputs': gate_hashes, 'commands': []}
    result_path = work / 'result.json'

    def save():
        result_path.write_text(json.dumps(report, indent=2) + '\n')

    def run(target):
        if port_inputs(port) != inputs:
            raise RuntimeError('port inputs changed during build')
        command = ['nice', '-n', '20', *base, target]
        report['commands'].append(command)
        save()
        with (work / (target + '.log')).open('xb') as log:
            subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT,
                           check=True)
        report[target] = 'PASS'
        save()

    save()
    try:
        for target in ('checksum', 'patch'):
            run(target)
        wrksrc = Path(subprocess.check_output([*base, '-V', 'WRKSRC'], env=env, text=True).strip())
        tested_source = source_pins(wrksrc)
        report['tested_source_inputs'] = tested_source
        run('stage')
        if source_pins(wrksrc) != tested_source:
            raise RuntimeError('source changed during stage build')
        staged = (work / 'workdirs' / str(port).lstrip('/') /
                  'work/stage/usr/local/bin/conmon')
        staged_sha = sha(staged)
        for name, args, markers in (
            ('pid-map', ['--source', str(wrksrc)],
             ('PASS distinct and reused PIDs, mutable globals, cached status;', 'PASS actual child dispatch, callback mutation, reused PID, unknown-child cache')),
            ('terminal', ['--binary', str(staged)],
             ('PASS passthrough early terminal False', 'PASS passthrough delayed terminal False',
              'PASS passthrough early terminal True', 'PASS passthrough delayed terminal True',
              'PASS delayed attach small input', 'PASS delayed attach backpressure')),
        ):
            verify_gates(tools, gate_dir, gate_hashes)
            if source_pins(wrksrc) != tested_source or sha(staged) != staged_sha:
                raise RuntimeError('source or staged binary changed during tests')
            command = ['nice', '-n', '20', 'python3.12', '-I', '-B',
                       str(gate_dir / ('test-conmon-' + name + '.py')), *args]
            report['commands'].append(command)
            save()
            log = work / ('test-' + name + '.log')
            with log.open('xb') as output:
                subprocess.run(command, env=env, stdout=output, stderr=subprocess.STDOUT, check=True)
            content = log.read_text()
            if any(marker not in content.splitlines() and
                   not any(line.startswith(marker + ' ') for line in content.splitlines())
                   for marker in markers):
                raise RuntimeError('missing regression test marker: ' + name)
            report['test-' + name] = 'PASS'
            save()
        for target in ('check-plist', 'package'):
            run(target)
        if port_inputs(port) != inputs:
            raise RuntimeError('port inputs changed during build')
        verify_gates(tools, gate_dir, gate_hashes)
        if source_pins(wrksrc) != tested_source or sha(staged) != staged_sha:
            raise RuntimeError('source or staged binary changed during package build')
        packages = list((work / 'workdirs' / str(port).lstrip('/') /
                         'work/pkg').glob('*.pkg'))
        if len(packages) != 1:
            raise RuntimeError('expected exactly one package archive')
        package = packages[0]
        payload = subprocess.check_output(
            ['/usr/bin/tar', '-xOf', str(package), '/usr/local/bin/conmon'])
        if hashlib.sha256(payload).hexdigest() != sha(staged):
            raise RuntimeError('package payload differs from staged conmon binary')
        report.update(result='PASS', package_path=str(package),
                      package_sha256=sha(package), stage_binary_sha256=sha(staged),
                      package_payload_matches_stage=True)
        save()
    except BaseException as exc:
        report.update(result='FAIL', error=repr(exc))
        save()
        raise
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
