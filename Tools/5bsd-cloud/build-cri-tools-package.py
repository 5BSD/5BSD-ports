#!/usr/bin/env python3.12
"""Qualify a fresh cri-tools revision-6 package; no install or guest execution.

Run under the maintained heavy-build queue. Linux outputs are cross-compiled
artifacts for later guest execution, never evidence of an executed inventory.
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
import time

PARSER_TESTS = {'TestCRILogLogicalLines', 'TestCRILogRejectsMalformed', 'TestCRILogReadErrors'}
PARSER_SUBTESTS = {'TestCRILogLogicalLines/' + name for name in
                   ('full', 'fragmented', 'interleaved', 'separate', 'empty', 'unfinished', 'metadata')}
PACKAGE = 'sigs.k8s.io/cri-tools/pkg/validate'
REVIEW_FILES = ('security_context_linux.go', 'security_context_unix.go')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def find_package_archive(work, pkgname):
    """Find the one real archive emitted by make package in the private work tree."""
    work = Path(work).resolve(strict=True)
    matches = list(work.rglob(pkgname + '.pkg'))
    real = [path for path in matches if not path.is_symlink()]
    if len(real) != 1:
        raise ValueError('expected one real package artifact')
    archive = real[0].resolve(strict=True)
    if not archive.is_file() or not archive.is_relative_to(work):
        raise ValueError('package artifact escaped private work tree')
    return archive


def package_binary_member(listing, prefix, name):
    """Select only normal spellings of one exact staged package binary."""
    path = prefix.rstrip('/') + '/bin/' + name
    allowed = {path, path.lstrip('/'), './' + path.lstrip('/')}
    members = [entry for entry in listing.splitlines() if entry in allowed]
    if len(members) != 1:
        raise ValueError('expected one exact package binary member: ' + name)
    return members[0]


def regular_tree(root, suffix=None):
    result = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError('symlink in reviewed input: ' + str(path))
        if path.is_file() and (suffix is None or path.suffix == suffix):
            result[str(path.relative_to(root))] = sha(path)
    return result


def port_inputs(port):
    files = [p for p in port.iterdir() if p.is_file() or p.is_symlink()]
    files += [p for p in (port / 'files').rglob('*') if p.is_file() or p.is_symlink()]
    if any(p.is_symlink() for p in files):
        raise ValueError('symlink in port inputs')
    return {str(p.relative_to(port)): sha(p) for p in sorted(files)}


def parser_gate(text):
    started, passed = set(), set()
    package_pass = 0
    for line in text.splitlines():
        if not line.startswith('{'):
            continue  # Normal make(1) progress surrounding Go JSON events.
        event = json.loads(line)
        action, test = event.get('Action'), event.get('Test')
        if action in ('fail', 'skip'):
            raise ValueError('failed or skipped parser test/package')
        if test:
            if event.get('Package') != PACKAGE:
                raise ValueError('unexpected test package')
            if action == 'run':
                if test in started:
                    raise ValueError('duplicate test run')
                started.add(test)
            if action == 'pass':
                if test in passed:
                    raise ValueError('duplicate test pass')
                passed.add(test)
        elif action == 'pass' and event.get('Package') == PACKAGE:
            package_pass += 1
    expected = PARSER_TESTS | PARSER_SUBTESTS
    if started != expected or passed != expected or package_pass != 1:
        raise ValueError('full parser suite/subtests not proven')
    return {'tests': sorted(PARSER_TESTS), 'subtests': sorted(PARSER_SUBTESTS),
            'package_pass': True, 'skips': 0}


def inventory(path):
    suites = json.loads(Path(path).read_text())
    if len(suites) != 1 or not suites[0].get('SuiteSucceeded') or not suites[0].get('SuiteConfig', {}).get('DryRun'):
        raise ValueError('expected successful single-suite dry inventory')
    selected, skipped = set(), set()
    for spec in suites[0]['SpecReports']:
        if spec.get('LeafNodeType') != 'It':
            continue
        name = ' '.join(spec.get('ContainerHierarchyTexts', []) + [spec['LeafNodeText']])
        if name in selected or name in skipped:
            raise ValueError('duplicate inventory name')
        if spec['State'] == 'passed':
            selected.add(name)
        elif spec['State'] == 'skipped':
            skipped.add(name)
        else:
            raise ValueError('unexpected dry inventory state')
    return selected, skipped


def inventory_gate(prior, current, added):
    old, old_skip = inventory(prior)
    new, new_skip = inventory(current)
    if len(old) != 67 or len(old_skip) != 5 or len(added) != 2 or old & added:
        raise ValueError('unexpected reference inventory')
    if new != old | added or new_skip != old_skip or len(new) != 69:
        raise ValueError('candidate does not equal prior67 plus exact2 with unchanged5 benchmarks')
    if any('benchmark' not in name.lower() for name in new_skip):
        raise ValueError('non-benchmark skipped in inventory')
    return {'native_functional': 69, 'benchmarks_skipped': 5,
            'added_cases': sorted(added), 'scope': 'dry registration only; no runtime assertions executed'}


def assignments(text):
    result = {}
    for item in shlex.split(text):
        if '=' not in item:
            raise ValueError('non-assignment in normal ports environment')
        key, value = item.split('=', 1)
        if not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*', key):
            raise ValueError('invalid environment assignment')
        result[key] = value
    return result


def reviewed_inputs(review, reference):
    """Pin original evidence paths; only validation sources map into reference."""
    frozen = {}
    validation = reference / 'pkg/validate'
    for original, digest in review['inputs_sha256'].items():
        path = Path(original)
        if not path.is_absolute() or not path.resolve().is_relative_to('/usr/obj'):
            raise ValueError('reviewed input must be under /usr/obj')
        if not path.is_file() or sha(path) != digest:
            raise ValueError('reviewed original changed: ' + str(path))
        frozen[str(path)] = digest
        if path.parent.name == 'validate':
            candidate = validation / path.name
            if not candidate.is_file() or sha(candidate) != digest:
                raise ValueError('reference validation source differs from reviewed original')
            frozen[str(candidate)] = digest
    return frozen


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ports', type=Path, required=True)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--reference-source', type=Path, required=True)
    p.add_argument('--reviewed', type=Path, required=True)
    p.add_argument('--prior-inventory', type=Path, required=True)
    args = p.parse_args()
    ports, work, reference, reviewed, prior = [x.resolve() for x in
        (args.ports, args.work, args.reference_source, args.reviewed, args.prior_inventory)]
    if not all(x.is_relative_to('/usr/obj') for x in (ports, work, reference, reviewed, prior)):
        p.error('all inputs and work must be under /usr/obj')
    if work.exists() or work.is_symlink():
        p.error('work must not exist')
    forbidden = {'MAKEFLAGS', 'MFLAGS', 'GOFLAGS', 'GOOS', 'GOARCH', 'GOENV', 'GOTOOLCHAIN',
                 'WRKDIRPREFIX', 'WRKSRC', 'STAGEDIR', 'GO_CMD', 'GO_ENV', 'MAKE_ENV', 'WRK_ENV',
                 'GO_TESTFLAGS', 'GO_TESTTARGET', 'NO_BUILD', 'NO_TEST', 'NO_STAGE', 'NO_PACKAGE'}
    present = sorted(k for k in forbidden if k in os.environ)
    if present:
        p.error('remove inherited build overrides: ' + ', '.join(present))
    port = ports / 'sysutils/cri-tools'
    before = port_inputs(port)
    frameworks = [ports / 'Mk/bsd.port.mk', ports / 'Mk/Uses/go.mk', ports / 'Mk/bsd.default-versions.mk', ports / 'Mk/bsd.commands.mk']
    reviewed_report = reviewed / 'result.json'
    review = json.loads(reviewed_report.read_text())
    if (review['result'] != 'SOURCE_PREPARED_NOT_BUILT' or
            review['checks'].get('unchanged_context_bytes') is not True or
            review['checks'].get('specs_moved') != 2 or
            any(review['checks'].get(k) is not True for k in ('gofmt',
                'patch_applies_security_context_linux.go', 'patch_applies_security_context_unix.go'))):
        p.error('reviewed source preparation did not pass')
    added = {name for name in review['missing_from_freebsd'] if 'SupplementalGroupsPolicy' in name}
    if len(added) != 2:
        p.error('expected exactly two reviewed supplemental-group names')
    original_inputs = reviewed_inputs(review, reference)
    expected = regular_tree(reference / 'pkg/validate', '.go')
    for name in REVIEW_FILES:
        if sha(reviewed / name) != review['outputs_sha256'][name]:
            p.error('reviewed source hash mismatch')
        expected[name] = sha(reviewed / name)
    frozen_paths = [reviewed_report, prior, *frameworks, *[reviewed / x for x in REVIEW_FILES]]
    frozen = {str(x): sha(x) for x in frozen_paths}
    frozen.update(original_inputs)
    reference_map = regular_tree(reference / 'pkg/validate', '.go')
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu']))
    if cpus < 1:
        p.error('invalid logical CPU count')
    os.umask(0o077)
    work.mkdir(parents=True)
    shutil.copyfile(__file__, work / 'builder.py')
    report = {'result': 'RUNNING', 'scope': 'revision6 native package/parser/dry-inventory qualification; Linux artifacts compiled only; guest execution pending',
              'logical_cpus': cpus, 'port_inputs': before, 'frozen_inputs': frozen,
              'reference_validation_source': reference_map, 'reviewed_validation_source': expected,
              'builder_sha256': sha(__file__), 'started': time.time(), 'commands': [], 'logs': {}}
    env = dict(os.environ, GOMAXPROCS=str(cpus))
    base = ['make', '-C', str(port), 'WRKDIRPREFIX=' + str(work / 'workdirs'),
            'PACKAGES=' + str(work / 'packages'), 'NO_DEPENDS=yes', 'MAKE_JOBS_NUMBER=' + str(cpus)]
    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    def guard():
        if port_inputs(port) != before or any(sha(Path(x)) != h for x, h in frozen.items()):
            raise ValueError('qualification input changed')
        if regular_tree(reference / 'pkg/validate', '.go') != reference_map:
            raise ValueError('reference source changed')
    def run(name, command, run_env=None, cwd=None):
        guard()
        report['commands'].append({'name': name, 'argv': command, 'cwd': str(cwd) if cwd else None})
        save()
        path = work / (name + '.log')
        with path.open('wb') as log:
            result = subprocess.run(command, env=env if run_env is None else run_env,
                                    cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
        report['logs'][path.name] = sha(path)
        report[name] = {'exit_code': result.returncode}
        save()
        if result.returncode:
            raise ValueError(name + ' failed')
        guard()
        return path
    def query(name):
        path = run('query-' + name, ['nice', '-n', '20', *base, '-V', name])
        return path.read_text().strip()
    save()
    try:
        if query('PKGNAME') != 'cri-tools-1.36.0_6':
            raise ValueError('expected cri-tools revision6')
        for target in ('checksum', 'patch'):
            run(target, ['nice', '-n', '20', *base, target])
        source, wrkdir = Path(query('WRKSRC')), Path(query('WRKDIR'))
        if not source.is_relative_to(work) or not wrkdir.is_relative_to(work):
            raise ValueError('ports source/work escaped fresh work')
        if regular_tree(source / 'pkg/validate', '.go') != expected:
            raise ValueError('fresh source differs from exact reviewed source')
        report['source_equivalence'] = 'PASS'
        go = Path(query('GO_CMD')).resolve()
        if shlex.split(query('SETENVI')) != ['/usr/bin/env', '-i']:
            raise ValueError('unsupported ports environment launcher')
        port_env = {}
        env_text = {}
        for key in ('WRK_ENV', 'MAKE_ENV', 'GO_ENV'):
            env_text[key] = query(key)
            port_env.update(assignments(env_text[key]))
        # Match ports do-test's clean SETENVI + WRK_ENV + MAKE_ENV + GO_ENV.
        port_env.update(GOPROXY='off', GOMAXPROCS=str(cpus), PWD=str(source))
        report['ports_go_environment'] = env_text
        report['compiler'] = {'path': str(go), 'sha256': sha(go)}
        go_info = run('go-env', ['nice', '-n', '20', str(go), 'env', '-json',
                      'GOVERSION', 'GOROOT', 'GOOS', 'GOARCH', 'GOTOOLCHAIN', 'GOFLAGS'], port_env, source)
        info = json.loads(go_info.read_text())
        if info['GOOS'] != 'freebsd' or info['GOARCH'] != 'amd64' or info['GOTOOLCHAIN'] != 'local':
            raise ValueError('unexpected native compiler environment')
        report['compiler']['environment'] = info
        compiler_files = [Path(info['GOROOT']) / 'VERSION']
        compiler_files += [Path(info['GOROOT']) / 'pkg/tool/freebsd_amd64' / x for x in ('compile', 'link')]
        compiler_hashes = {str(x): sha(x) for x in compiler_files}
        frozen.update(compiler_hashes)
        frozen[str(go)] = sha(go)
        report['compiler']['tool_inputs'] = compiler_hashes
        if query('GO_TESTTARGET') != './pkg/validate':
            raise ValueError('normal port test target is not full pkg/validate')
        test_log = run('test', ['nice', '-n', '20', *base,
                       'GO_TESTFLAGS=-json -count=1 -mod=vendor -p ' + str(cpus), 'test'])
        report['parser_tests'] = parser_gate(test_log.read_text())
        for target in ('stage', 'check-plist', 'package'):
            run(target, ['nice', '-n', '20', *base, target])
        if regular_tree(source / 'pkg/validate', '.go') != expected:
            raise ValueError('reviewed source changed during build')
        stage = Path(query('STAGEDIR'))
        prefix = query('PREFIX')
        if not stage.is_relative_to(work):
            raise ValueError('stage escaped work')
        binaries = {name: stage / prefix.lstrip('/') / 'bin' / name for name in ('crictl', 'critest')}
        archive = find_package_archive(work, 'cri-tools-1.36.0_6')
        manifest = json.loads(subprocess.check_output(['tar', '-xOf', str(archive), '+COMPACT_MANIFEST']))
        if manifest.get('name') != 'cri-tools' or manifest.get('version') != '1.36.0_6':
            raise ValueError('wrong package manifest identity')
        package_listing = subprocess.check_output(['tar', '-tf', str(archive)], text=True)
        for name, binary in binaries.items():
            member = package_binary_member(package_listing, prefix, name)
            payload = subprocess.check_output(['tar', '-xOf', str(archive), member])
            if hashlib.sha256(payload).hexdigest() != sha(binary):
                raise ValueError('package payload differs from staged ' + name)
        report['package'] = {'path': str(archive), 'sha256': sha(archive), 'payloads': {k: sha(v) for k, v in binaries.items()}}
        inventory_path = work / 'native-selection.json'
        run('native-inventory', ['nice', '-n', '20', str(binaries['critest']), '--ginkgo.dry-run',
            '--ginkgo.no-color', '--ginkgo.skip=benchmark', '--ginkgo.fail-on-empty',
            '--ginkgo.json-report=' + str(inventory_path),
            '--runtime-endpoint=unix:///nonexistent-5bsd-cri-selection.sock',
            '--image-endpoint=unix:///nonexistent-5bsd-cri-selection.sock'])
        report['inventory'] = inventory_gate(prior, inventory_path, added)
        report['inventory']['sha256'] = sha(inventory_path)
        cross_env = dict(port_env, GOOS='linux', GOARCH='amd64', CGO_ENABLED='0')
        ldflags = query('GO_LDFLAGS')
        report['linux_artifacts'] = {}
        for name, target in [('linux-critest', './cmd/critest'), ('linux-validate.test', './pkg/validate')]:
            output = work / name
            run(name, ['nice', '-n', '20', str(go), 'test', '-c', '-p', str(cpus), '-mod=vendor',
                       '-ldflags=' + ldflags, '-o', str(output), target], cross_env, source)
            report['linux_artifacts'][name] = {'path': str(output), 'sha256': sha(output), 'executed': False}
        report['linux_inventory'] = {'expected_functional': 117, 'executed': False, 'status': 'PENDING_LINUX_GUEST_EXECUTION'}
        guard()
        if regular_tree(source / 'pkg/validate', '.go') != expected:
            raise ValueError('source changed during cross compilation')
        report['result'] = 'PASS_NATIVE_PACKAGE_LINUX_EXECUTION_AND_GUEST_RUNTIME_PENDING'
    except Exception as error:
        report.update(result='FAIL', error=str(error))
    report['finished'] = time.time()
    save()
    print(json.dumps({'result': report['result'], 'receipt': str(work / 'result.json')}))
    return int(report['result'] == 'FAIL')


if __name__ == '__main__':
    raise SystemExit(main())
