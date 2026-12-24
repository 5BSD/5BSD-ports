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


DEFAULT_RDOM_INCLUDE_ROOT = Path('/usr/obj/usr/src/amd64.amd64/tmp/usr/include')
RDOM_SOURCE_HEADER = Path('/usr/src/sys/sys/rdom.h')
# What a shipped ocijail must never contain: test-build defines and the fake
# kernel backend (design 6, review N8 and review 4 L5).  Every OCIJAIL_TEST_*
# define of the port's sources is listed (test-ocijail-rdom-header.py checks
# that against files/rdom and files/patch-*); OCIJAIL_TEST_SKIP_RDOM_MEMORY_POLICY
# was E5-3's first, separate memory knob (now OCIJAIL_TEST_SKIP_RDOM_POLICY
# skips both policy calls) and stays listed so it cannot come back unscanned.
FORBIDDEN_IN_SHIPPED = (b'fake_device', b'OCIJAIL_TEST_RDOM_FAULT_POINT',
                        b'OCIJAIL_TEST_SKIP_RDOM_POLICY',
                        b'OCIJAIL_TEST_SKIP_RDOM_MEMORY_POLICY', b'OCIJAIL_TEST_FAKE_RDOM',
                        b'rdom-conformance')


def validate_rdom_include_root(root, source_header=RDOM_SOURCE_HEADER):
    """Require the staged world's rdom.h to be the one the source tree has."""
    root = Path(root).resolve(strict=True)
    source_header = Path(source_header).resolve(strict=True)
    if not root.is_relative_to('/usr/obj'):
        raise ValueError('rdom include root must be under /usr/obj')
    header = (root / 'sys/rdom.h').resolve(strict=True)
    if not header.is_file():
        raise ValueError('staged sys/rdom.h is missing')
    if sha(header) != sha(source_header):
        raise ValueError('staged sys/rdom.h does not match the source tree (stale header)')
    return header


def stage_rdom_include(header, work):
    """Copy only rdom.h into a private include dir, so no other staged header shadows the host's."""
    destination = work / 'rdom-include' / 'sys'
    destination.mkdir(parents=True)
    shutil.copyfile(header, destination / 'rdom.h')
    return destination.parent


def scan_shipped_binary(path):
    data = Path(path).read_bytes()
    found = [m.decode() for m in FORBIDDEN_IN_SHIPPED if m in data]
    if found:
        raise ValueError('shipped binary contains test-build code: ' + ', '.join(found))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ports', type=Path, required=True,
                        help='maintained ports framework checkout under /usr/obj')
    parser.add_argument('--work', type=Path, required=True,
                        help='new isolated build directory under /usr/obj')
    parser.add_argument('--rdom-include-root', type=Path, default=None,
                        help='matching buildworld staged include root under /usr/obj (for example '
                             + str(DEFAULT_RDOM_INCLUDE_ROOT) + '); its sys/rdom.h must equal the '
                             'source tree header and is the one the resource-domain client builds '
                             'against; without it the installed system header is used, unverified')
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
    rdom_root = None
    if args.rdom_include_root is not None:
        header = validate_rdom_include_root(args.rdom_include_root)
        rdom_root = stage_rdom_include(header, work)
    base = ['make', '-C', str(port), 'PORTSDIR=' + str(ports),
            '__MAKE_CONF=/dev/null', 'DISTDIR=' + str(ports / 'distfiles'),
            'FETCH_CMD=/usr/bin/false', 'WRKDIRPREFIX=' + str(work / 'workdirs'),
            'PACKAGES=' + str(work / 'packages'), 'PORT_DBDIR=' + str(work / 'options'),
            'BATCH=yes', 'NO_DEPENDS=yes', 'MAKE_JOBS_NUMBER=' + str(cpus)]
    if rdom_root is not None:
        base.append('RDOM_INCLUDE_ROOT=' + str(rdom_root))
    report = {'result': 'RUNNING',
              'scope': 'current-port ocijail source-bound build, parser and upstream create tests; guest runtime separate',
              'port_inputs': inputs,
              'builder_sha256': sha(retained_builder),
              'rdom_header': ('system (unverified)' if rdom_root is None else
                              {'path': str(rdom_root / 'sys/rdom.h'), 'sha256': sha(rdom_root / 'sys/rdom.h')}),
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
        # E5-3 (design O4, 6.1): the RCTL memory path stays removed.
        run('rss-path-removed', ['sh', str(root / 'sysutils/ocijail/files/tests/rss-path-removed.sh'),
                                 str(wrksrc / 'ocijail')], require='PASS rss path removed')
        if rdom_root is not None:
            # The header the build used is the one validated (recorded by the port).
            used = (wrksrc.parent / 'rdom-header.sha256')
            if not used.is_file() or used.read_text().strip() != sha(rdom_root / 'sys/rdom.h'):
                raise ValueError('port did not build against the validated rdom.h')
            files = root / 'sysutils/ocijail/files'
            for name, sources, marker in (
                ('rdom-client', ['tests/rdom-client.cpp', str(wrksrc / 'ocijail/rdom_client.cpp')],
                 'rdom client checks'),
                ('rdom-runtime', ['tests/rdom-runtime.cpp', str(wrksrc / 'ocijail/rdom_client.cpp'),
                                  str(wrksrc / 'ocijail/rdom_runtime.cpp')], 'rdom runtime checks'),
                ('rdom-apply', ['tests/rdom-apply.cpp', str(wrksrc / 'ocijail/rdom_client.cpp'),
                                str(wrksrc / 'ocijail/rdom_runtime.cpp'),
                                str(wrksrc / 'ocijail/rdom_apply.cpp')], 'rdom apply checks'),
            ):
                binary = work / (name + '-test')
                run(name + '-test-build',
                    ['c++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-I' + str(wrksrc),
                     '-I' + str(rdom_root), '-isystem', str(headers),
                     '-I' + str(files / 'tests'), *[str(files / x) if x.startswith('tests/') else x for x in sources],
                     '-o', str(binary)])
                run(name + '-test', [str(binary)], require=marker)
            # E5-3 review 2 M-A: the mutation build's rdom_apply.cpp against the fake
            # (the define reaches only this test program, never the shipped binary).
            mutation = work / 'rdom-mutation-test'
            run('rdom-mutation-test-build',
                ['c++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-DOCIJAIL_TEST_SKIP_RDOM_POLICY',
                 '-I' + str(wrksrc), '-I' + str(rdom_root), '-isystem', str(headers),
                 '-I' + str(files / 'tests'), str(files / 'tests/rdom-mutation.cpp'),
                 str(wrksrc / 'ocijail/rdom_client.cpp'), str(wrksrc / 'ocijail/rdom_runtime.cpp'),
                 str(wrksrc / 'ocijail/rdom_apply.cpp'), '-o', str(mutation)])
            run('rdom-mutation-test', [str(mutation)], require='rdom mutation checks')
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
        scan_shipped_binary(stage_binary)
        report['shipped_binary_scan'] = 'PASS (no test-build code)'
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
