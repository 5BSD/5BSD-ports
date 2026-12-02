#!/usr/bin/env python3.12
"""Candidate source-bound CoreDNS port build; not a runtime qualification."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from worker_package_build_provenance import port_inputs

TEST_PACKAGES = ('./plugin/pkg/dnstest', './plugin/kubernetes', './plugin/forward', './plugin/cache',
                 './plugin/health', './plugin/ready')
DISTFILES = {'v1.15.0.mod': '067c6455891b8d0c05eede64c968d8bedec704ce1da6349186913bdb641c06f7',
             'v1.15.0.zip': '93b678a0c96186816c03f1867286098aa7b00eb05cfa469ca7eccfa6c78ec0ab'}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tree_hash(root):
    root = Path(root).resolve(strict=True)
    h = hashlib.sha256()
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs.sort(); names.sort()
        for name in dirs + names:
            p = Path(current) / name
            relative = str(p.relative_to(root))
            if p.is_symlink(): item = ['link', relative, os.readlink(p)]
            elif p.is_file(): item = ['file', relative, sha(p)]
            elif p.is_dir(): item = ['dir', relative]
            else: raise ValueError('unsupported toolchain entry: ' + str(p))
            h.update(json.dumps(item, separators=(',', ':')).encode() + b'\n')
    return h.hexdigest()


def verify_cache(root, receipt):
    root = Path(root).resolve(strict=True)
    files = receipt.get('files')
    if (receipt.get('scope') != 'offline full proxy cache input snapshot; not build qualification'
            or not isinstance(files, dict) or len(receipt.get('modules', [])) != 359
            or 'pkg/mod/cache/download/github.com/golang-jwt/jwt/v4/@v/v4.5.0.mod' not in files):
        raise ValueError('unexpected dependency receipt')
    for name, info in files.items():
        path = root / name
        resolved = path.resolve(strict=True)
        if path.is_symlink() or not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError('unsafe cache input: ' + name)
        if resolved.stat().st_size != info['size'] or sha(resolved) != info['sha256']:
            raise ValueError('changed cache input: ' + name)


def verify_tests(log):
    packages, cases, failures = set(), set(), []
    for line in Path(log).read_text().splitlines():
        try: event = json.loads(line)
        except ValueError: continue
        if not isinstance(event, dict): continue
        package, action, test = event.get('Package'), event.get('Action'), event.get('Test')
        if action == 'fail': failures.append((package, test))
        if action == 'pass' and package and test: cases.add(package)
        if action == 'pass' and package and not test: packages.add(package)
    expected = {'github.com/coredns/coredns/' + name[2:] for name in TEST_PACKAGES}
    if failures or not expected <= packages or not expected <= cases:
        raise ValueError(f'incomplete CoreDNS tests: failures={failures[:5]}, missing_packages={expected - packages}, no_cases={expected - cases}')
    return sorted(expected)


def copy_pinned_cache(source, dest, receipt):
    source = Path(source).resolve(strict=True)
    dest = Path(dest)
    for name in receipt['files']:
        path = source / name
        resolved = path.resolve(strict=True)
        if path.is_symlink() or not resolved.is_relative_to(source) or not resolved.is_file():
            raise ValueError('unsafe cache input: ' + name)
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(resolved, target)
    verify_cache(dest, receipt)


def verify_plugins(output):
    names = set(output.splitlines())
    for required in ('kubernetes', 'forward', 'cache', 'health', 'ready'):
        if required not in names:
            raise ValueError('missing compiled plugin: ' + required)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ports', type=Path, required=True)
    p.add_argument('--work', type=Path, required=True)
    p.add_argument('--cache-receipt', type=Path, required=True)
    p.add_argument('--cache-receipt-sha256', required=True)
    a = p.parse_args()
    ports = a.ports.resolve(strict=True); work = a.work.absolute()
    if not ports.is_relative_to('/usr/obj') or not work.is_relative_to('/usr/obj') or work.exists():
        p.error('ports and new work directory must be under /usr/obj')
    receipt_path = a.cache_receipt.resolve(strict=True)
    if sha(receipt_path) != a.cache_receipt_sha256:
        p.error('dependency receipt hash mismatch')
    cache_receipt = json.loads(receipt_path.read_text())
    source_cache = ports / 'distfiles/go/dns_coredns'
    verify_cache(source_cache, cache_receipt)
    distdir = source_cache / 'coredns-v1.15.0'
    for name, digest in DISTFILES.items():
        if sha(distdir / name) != digest:
            p.error('distfile hash mismatch: ' + name)
    port = ports / 'dns/coredns'; before = port_inputs(port)
    toolchain_sha = tree_hash('/usr/local/go126')
    cpus = int(subprocess.check_output(['sysctl', '-n', 'hw.ncpu'], text=True).strip())
    os.umask(0o077); work.mkdir(mode=0o700)
    for name in ('gotmp', 'gocache'): (work / name).mkdir()
    private_dist = work / 'distfiles'
    private_cache = private_dist / 'go/dns_coredns'
    copy_pinned_cache(source_cache, private_cache, cache_receipt)
    private_source = private_cache / 'coredns-v1.15.0'
    private_source.mkdir(parents=True)
    for name, digest in DISTFILES.items():
        shutil.copyfile(distdir / name, private_source / name)
        if sha(private_source / name) != digest: raise ValueError('private distfile hash mismatch')
    provenance = Path(__file__).with_name('worker_package_build_provenance.py')
    provenance_sha = sha(provenance)
    shutil.copyfile(__file__, work / 'builder.py')
    shutil.copyfile(provenance, work / 'worker_package_build_provenance.py')
    if sha(work / 'worker_package_build_provenance.py') != provenance_sha:
        raise ValueError('provenance helper changed while copying')
    env = dict(os.environ, HOME=str(work), TMPDIR=str(work / 'gotmp'), GOTMPDIR=str(work / 'gotmp'),
               GOCACHE=str(work / 'gocache'), GOTOOLCHAIN='local', GOPROXY='off', GOSUMDB='off')
    base = ['make', '-C', str(port), 'PORTSDIR=' + str(ports), '__MAKE_CONF=/dev/null',
            'WRKDIRPREFIX=' + str(work / 'workdirs'), 'PORT_DBDIR=' + str(work / 'options'), 'DISTDIR=' + str(private_dist),
            'DEFAULT_VERSIONS=go=1.26', 'NO_DEPENDS=yes', 'BATCH=yes', 'CGO_ENABLED=0',
            'GO_GOPROXY=off', 'GO_GOSUMDB=off', 'MAKE_JOBS_NUMBER=' + str(cpus),
            'GO_BUILDFLAGS=-buildmode=exe -trimpath -buildvcs=false -mod=vendor -tags=netgo',
            'GO_TESTTARGET=' + ' '.join(TEST_PACKAGES),
            f'GO_TESTFLAGS=-json -count=1 -p={cpus} -mod=vendor -tags=netgo']
    report = {'result': 'RUNNING', 'scope': 'experimental static port package, no OCI/runtime/DNS qualification',
              'port_inputs': before, 'distfiles': DISTFILES, 'cache_receipt_sha256': a.cache_receipt_sha256,
              'builder_sha256': sha(__file__), 'provenance_helper_sha256': provenance_sha,
              'go_version': subprocess.check_output(['/usr/local/bin/go126', 'version'], text=True).strip(), 'go_toolchain_tree_sha256': toolchain_sha,
              'logical_cpus': cpus, 'commands': [], 'test_packages': TEST_PACKAGES}
    def save(): (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    save()
    try:
        for target in ('checksum', 'patch', 'build', 'test', 'stage', 'check-plist', 'package'):
            if port_inputs(port) != before: raise ValueError('port inputs changed during build')
            cmd = ['nice', '-n', '20', *base, target]; report['commands'].append(cmd); save()
            with (work / (target + '.log')).open('xb') as log:
                subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
            if target == 'patch':
                # go:modules uses -e, which may emit errors but still return
                # success. Repeat both steps without -e against only the
                # pinned private proxy, before accepting the source tree.
                src = work / 'workdirs' / str(port).lstrip('/') / 'work/github.com/coredns/coredns@v1.15.0'
                strict_env = dict(env, CGO_ENABLED='0', GOMODCACHE=str(private_cache / 'pkg/mod'),
                                  GOPROXY=(private_cache / 'pkg/mod/cache/download').as_uri())
                for action in ('tidy', 'vendor'):
                    strict = ['/usr/local/bin/go126', 'mod', action]
                    report['commands'].append(strict); save()
                    with (work / ('strict-' + action + '.log')).open('xb') as log:
                        subprocess.run(strict, cwd=src, env=strict_env, stdout=log, stderr=subprocess.STDOUT, check=True)
                report['strict_offline_vendor'] = 'PASS'
            if target == 'test': report['tested_packages'] = verify_tests(work / 'test.log')
            report[target] = 'PASS'; save()
        verify_cache(private_cache, cache_receipt)
        if tree_hash('/usr/local/go126') != toolchain_sha: raise ValueError('Go toolchain changed during build')
        wrk = work / 'workdirs' / str(port).lstrip('/') / 'work'
        archives = list((wrk / 'pkg').glob('*.pkg'))
        if len(archives) != 1 or archives[0].is_symlink(): raise ValueError('expected one package')
        archive = archives[0]; metadata = json.loads(subprocess.check_output(['tar', '-xOf', str(archive), '+COMPACT_MANIFEST'], text=True))
        if metadata.get('origin') != 'dns/coredns': raise ValueError('unexpected package origin')
        binary = wrk / 'stage/usr/local/bin/coredns'; payload = subprocess.check_output(['tar', '-xOf', str(archive), '/usr/local/bin/coredns'], stderr=subprocess.PIPE)
        binary_sha = sha(binary)
        if hashlib.sha256(payload).hexdigest() != binary_sha: raise ValueError('package payload does not match stage')
        identity = subprocess.check_output(['file', '-b', str(binary)], text=True).strip()
        if not all(x in identity for x in ('FreeBSD', 'x86-64', 'statically linked')): raise ValueError('static native amd64 ELF required: ' + identity)
        plugins = subprocess.check_output([str(binary), '-plugins'], text=True)
        verify_plugins(plugins)
        (work / 'plugins.txt').write_text(plugins)
        report.update(result='PASS', package_path=str(archive), package_sha256=sha(archive),
                      binary=str(binary), binary_sha256=binary_sha, binary_identity=identity,
                      package_payload_matches_stage=True, package_origin=metadata['origin'])
        save()
    except Exception as error:
        report.update(result='FAIL', error=f'{type(error).__name__}: {error}'); save(); raise


if __name__ == '__main__': main()
