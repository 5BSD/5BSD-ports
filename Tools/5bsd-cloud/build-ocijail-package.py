#!/usr/bin/env python3.12
"""Build and qualify the maintained ocijail port without installing it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from worker_package_build_provenance import port_inputs


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


USER_GATE_FILES = (
    'test-ocijail-user.py', 'ocijail-user-test.cpp',
    'test-ocijail-id-validation.py', 'ocijail-id-validation-test.cpp',
)


def snapshot_user_gates(tools, work):
    """Freeze test inputs; reject drift while the snapshot is being copied."""
    destination = work / 'user-gates'
    destination.mkdir()
    pins = {name: sha(tools / name) for name in USER_GATE_FILES}
    for name in USER_GATE_FILES:
        shutil.copyfile(tools / name, destination / name)
    verify_user_gates(tools, destination, pins)
    return pins


def verify_user_gates(tools, destination, pins):
    if set(pins) != set(USER_GATE_FILES):
        raise ValueError('incomplete user gate pins')
    for name, digest in pins.items():
        if sha(tools / name) != digest or sha(destination / name) != digest:
            raise ValueError('user gate input changed: ' + name)


def verify_process_source(source, expected):
    if sha(source / 'ocijail/process.cpp') != expected:
        raise ValueError('tested process source changed during qualification')


def source_header_pins(wrksrc, headers, cli_headers):
    """Pin local header trees; detects persistent drift, not transient changes."""
    pins = {}
    for label, root in (("source", wrksrc), ("json", headers), ("cli", cli_headers)):
        for path in sorted(root.rglob("*")):
            if path.is_symlink():
                raise ValueError("symlink in header tree: " + str(path))
            if path.is_file() and (label != "source" or path.suffix in (".h", ".hpp", ".hh", ".hxx", ".inc")):
                pins[label + "/" + str(path.relative_to(root))] = sha(path)
    if not pins or not any(k.startswith("source/") for k in pins):
        raise ValueError("missing source headers")
    if not any(k.startswith("json/") for k in pins) or not any(k.startswith("cli/") for k in pins):
        raise ValueError("missing dependency headers")
    return pins


def verify_source_headers(wrksrc, headers, cli_headers, expected):
    if source_header_pins(wrksrc, headers, cli_headers) != expected:
        raise ValueError("header inputs changed during qualification")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True,
                        help='maintained ports framework checkout under /usr/obj')
    parser.add_argument('--work', type=Path, required=True,
                        help='new isolated build directory under /usr/obj')
    args = parser.parse_args(argv)
    if args.ports.is_symlink():
        parser.error('ports and source roots must not be symlinks')
    ports, work = args.ports.resolve(), args.work.resolve()
    root = Path(__file__).resolve().parents[2]
    port = root / 'sysutils/ocijail'
    if (not ports.is_relative_to('/usr/obj') or not work.is_relative_to('/usr/obj')
            or not port.is_relative_to('/usr/obj') or work.exists()):
        parser.error('ports, source and new work paths must be under /usr/obj')
    if port.is_symlink():
        parser.error('ports and source roots must not be symlinks')
    inputs = port_inputs(port)
    cpus = int(subprocess.check_output(['/sbin/sysctl', '-n', 'hw.ncpu'], text=True))
    if cpus < 1:
        parser.error('invalid logical CPU count')
    os.umask(0o077)
    work.mkdir(parents=True)
    (work / 'options').mkdir()
    tools = root / 'Tools/5bsd-cloud'
    user_gate_pins = snapshot_user_gates(tools, work)
    retained_builder = work / 'builder.py'
    shutil.copyfile(Path(__file__), retained_builder)
    env = dict(os.environ, PATH='/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin',
               HOME=str(work), INSTALL_AS_USER='true', LC_ALL='C')
    base = ['make', '-C', str(port), 'PORTSDIR=' + str(ports),
            '__MAKE_CONF=/dev/null', 'DISTDIR=' + str(ports / 'distfiles'),
            'FETCH_CMD=/usr/bin/false', 'WRKDIRPREFIX=' + str(work / 'workdirs'),
            'PACKAGES=' + str(work / 'packages'), 'PORT_DBDIR=' + str(work / 'options'),
            'BATCH=yes', 'NO_DEPENDS=yes', 'MAKE_JOBS_NUMBER=' + str(cpus)]
    report = {'result': 'RUNNING',
              'scope': 'current-port ocijail source-bound build, parser and upstream create tests; guest runtime separate',
              'port_inputs': inputs,
              'builder_sha256': sha(retained_builder),
              'logical_cpus': cpus, 'user_gate_inputs': user_gate_pins, 'commands': []}
    result_path = work / 'result.json'

    def save():
        result_path.write_text(json.dumps(report, indent=2) + '\n')

    def run(name, command, *, cwd=None, require=None):
        if port_inputs(port) != inputs:
            raise RuntimeError('port inputs changed during build')
        command = ['nice', '-n', '20', *command]
        report['commands'].append(command)
        save()
        with (work / (name + '.log')).open('xb') as log:
            subprocess.run(command, cwd=cwd, env=env, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        if require and require not in (work / (name + '.log')).read_text():
            raise RuntimeError(name + ' did not emit its expected pass marker')
        report[name] = 'PASS'
        save()

    save()
    try:
        for target in ('checksum', 'patch'):
            run(target, [*base, target])
        wrksrc = Path(subprocess.check_output(
            [*base, '-V', 'WRKSRC'], env=env, text=True).strip())
        headers = wrksrc.parent / 'headers/include'
        cli_headers = wrksrc.parent / 'headers/CLI11-2.3.2/include'
        header_pins = source_header_pins(wrksrc, headers, cli_headers)
        report['header_inputs'] = header_pins
        process_sha = sha(wrksrc / 'ocijail/process.cpp')
        report['user_gate_process_sha256'] = process_sha
        for name, marker in (
            ('test-ocijail-user.py', 'PASS: omitted and valid users accepted; explicit null rejected'),
            ('test-ocijail-id-validation.py', 'PASS: OCI uid and gid integer boundaries and invalid inputs'),
        ):
            verify_user_gates(tools, work / 'user-gates', user_gate_pins)
            verify_process_source(wrksrc, process_sha)
            verify_source_headers(wrksrc, headers, cli_headers, header_pins)
            run(name.removesuffix('.py'), ['python3.12', '-B', str(work / 'user-gates' / name),
                '--source', str(wrksrc), '--json-include', str(headers),
                '--cli-include', str(cli_headers)], require=marker)
            verify_user_gates(tools, work / 'user-gates', user_gate_pins)
            verify_process_source(wrksrc, process_sha)
            verify_source_headers(wrksrc, headers, cli_headers, header_pins)
        parser_binary = work / 'resource-validation-test'
        run('resource-test-build',
            ['c++', '-std=c++20', '-Wall', '-Wextra', '-Werror',
             '-I' + str(wrksrc), '-isystem', str(headers),
             str(root / 'Tools/5bsd-cloud/ocijail-update-resources-test.cpp'),
             '-o', str(parser_binary)])
        run('resource-test', [str(parser_binary)],
            require='PASS 63 resource validation cases (no jail syscalls)')
        run('stage', [*base, 'stage'])
        run('upstream-create-test', ['python3.12', '-B',
            str(wrksrc / 'test/create_test.py')], cwd=wrksrc)
        for target in ('check-plist', 'package'):
            run(target, [*base, target])
        if port_inputs(port) != inputs:
            raise RuntimeError('port inputs changed during build')
        verify_user_gates(tools, work / 'user-gates', user_gate_pins)
        verify_process_source(wrksrc, process_sha)
        verify_source_headers(wrksrc, headers, cli_headers, header_pins)
        stage_binary = (work / 'workdirs' / str(port).lstrip('/') /
                        'work/stage/usr/local/bin/ocijail')
        packages = list((work / 'workdirs' / str(port).lstrip('/') /
                         'work/pkg').glob('*.pkg'))
        if len(packages) != 1:
            raise RuntimeError('expected exactly one package archive')
        package = packages[0]
        payload = subprocess.check_output(
            ['/usr/bin/tar', '-xOf', str(package), '/usr/local/bin/ocijail'])
        if hashlib.sha256(payload).hexdigest() != sha(stage_binary):
            raise RuntimeError('package payload differs from staged ocijail binary')
        report.update(result='PASS', package_path=str(package),
                      package_sha256=sha(package), stage_binary_sha256=sha(stage_binary),
                      package_payload_matches_stage=True)
        save()
    except BaseException as exc:
        report.update(result='FAIL', error=repr(exc))
        save()
        raise
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
