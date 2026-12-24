import importlib.util
import contextlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-native-control-package.py'))
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class BuilderTests(unittest.TestCase):
    def run_fake_build(self, root, package_kind='control-plane', failure=None):
        ports = root / 'ports'
        origin, binaries = builder.PACKAGES[package_kind]
        port = ports / origin
        port.mkdir(parents=True)
        (port / 'Makefile').write_text('PORTREVISION= 3\n')
        (port / 'files').mkdir()
        (port / 'files' / 'patch-a').write_text('patch')
        work = root / 'evidence'
        wrkdir = work / 'workdirs' / str(port).lstrip('/') / 'work'
        stage = wrkdir / 'stage'
        calls = []

        def fake_run(command, **kwargs):
            target = command[-1]
            calls.append(target)
            if target == failure:
                raise subprocess.CalledProcessError(1, command)
            if target == 'stage':
                bindir = stage / 'usr/local/bin'
                bindir.mkdir(parents=True)
                for name in binaries:
                    (bindir / name).write_bytes(('binary:' + name).encode())
                if failure == 'mutate-port':
                    (port / 'files' / 'patch-a').write_text('changed')
            if target == 'package':
                pkgdir = wrkdir / 'pkg'
                pkgdir.mkdir(parents=True)
                with tarfile.open(pkgdir / 'fixture.pkg', 'w') as archive:
                    manifest = json.dumps({'name': builder.PACKAGE_NAMES[package_kind],
                                           'origin': origin, 'version': '1.2.3_3',
                                           'abi': 'FreeBSD:16:amd64', 'prefix': '/usr/local'}).encode()
                    info = tarfile.TarInfo('+COMPACT_MANIFEST')
                    info.size = len(manifest)
                    archive.addfile(info, io.BytesIO(manifest))
                    for name in binaries:
                        if failure == 'missing-payload' and name == binaries[-1]:
                            continue
                        file = stage / 'usr/local/bin' / name
                        data = (b'wrong' if failure == 'wrong-payload' and name == binaries[-1]
                                else file.read_bytes())
                        info = tarfile.TarInfo('/usr/local/bin/' + name)
                        info.size = len(data)
                        archive.addfile(info, io.BytesIO(data))
                if failure == 'duplicate-package':
                    (pkgdir / 'other.pkg').write_bytes(b'other')

        def checked_output(command, **kwargs):
            if command[:2] == ['sysctl', '-n']:
                return b'2\n'
            if command == [str(builder.GO_ROOT / 'bin/go'), 'version']:
                return 'go version go1.26.10 freebsd/amd64\n'
            self.assertEqual(command[:2], ['tar', '-xOf'])
            with tarfile.open(command[2]) as archive:
                try:
                    return archive.extractfile(command[3]).read()
                except KeyError:
                    raise subprocess.CalledProcessError(1, command) from None

        original = Path.is_relative_to
        def relative(path, other):
            return original(path, root) if other == '/usr/obj' else original(path, other)
        argv = ['builder', '--ports', str(ports), '--work', str(work),
                '--package', package_kind, '--expected-portrevision', '3',
                '--expected-version', '1.2.3_3', '--expected-abi', 'FreeBSD:16:amd64']
        with patch.object(sys, 'argv', argv), patch.object(Path, 'is_relative_to', relative), \
                patch.object(builder.subprocess, 'run', side_effect=fake_run), \
                patch.object(builder.subprocess, 'check_output', side_effect=checked_output), \
                patch.object(builder, 'toolchain_inputs', return_value={'/usr/local/go126/bin/go': 'a' * 64}), \
                contextlib.redirect_stdout(io.StringIO()):
            status = builder.main()
        return status, json.loads((work / 'result.json').read_text()), calls

    def test_fake_build_runs_all_steps_and_checks_real_archives(self):
        for kind in builder.PACKAGES:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as d:
                status, report, calls = self.run_fake_build(Path(d), kind)
                self.assertEqual(status, 0)
                self.assertEqual(calls, ['checksum', 'patch', 'build', 'stage', 'check-plist', 'package'])
                self.assertEqual(report['result'], 'PASS')
                self.assertEqual(report['package_payload'], 'PASS')
                self.assertEqual(report['package_identity']['name'], builder.PACKAGE_NAMES[kind])
                self.assertEqual(report['go_version'], 'go version go1.26.10 freebsd/amd64')
                self.assertEqual(set(report['binary_sha256']), set(builder.PACKAGES[kind][1]))
                self.assertIn('no tests', report['scope'])
                self.assertNotIn('tests', report)
                self.assertTrue(Path(report['package_path']).is_file())
                self.assertEqual(builder.sha(report['package_path']), report['package_sha256'])

    def test_fake_build_rejects_failures_and_preserves_failure_receipt(self):
        for failure in ('patch', 'mutate-port', 'duplicate-package', 'missing-payload', 'wrong-payload'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as d:
                status, report, calls = self.run_fake_build(Path(d), failure=failure)
                self.assertEqual(status, 1)
                self.assertEqual(report['result'], 'FAIL')
                self.assertNotIn('package_payload', report)
                self.assertNotIn('package_sha256', report)
                if failure in ('patch', 'mutate-port'):
                    self.assertNotIn('package', calls)

    def test_inputs_match_strict_verifier_and_detect_changes(self):
        from worker_package_build_provenance import port_inputs
        # The production verifier requires /usr/obj. Replace only its path
        # guard for this local fixture; its traversal and hashes remain real.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'Makefile').write_text('PORTREVISION= 3\n')
            (root / 'pkg-descr').write_text('description')
            (root / 'files').mkdir()
            (root / 'files' / 'patch-x').write_text('patch')
            original = Path.is_relative_to
            def relative(path, other):
                return True if other == '/usr/obj' else original(path, other)
            with patch.object(Path, 'is_relative_to', relative):
                baseline = builder.inputs(root)
                self.assertEqual(baseline, port_inputs(root))
                self.assertEqual(builder.revision(root), 3)
                (root / 'files' / 'patch-x').write_text('changed')
                self.assertNotEqual(baseline, builder.inputs(root))
                (root / 'files' / 'link').symlink_to(root / 'pkg-descr')
                with self.assertRaises(ValueError):
                    builder.inputs(root)

    def test_payload_checks_all_binaries_and_rejects_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bindir = root / 'usr/local/bin'
            bindir.mkdir(parents=True)
            for name in ('etcd', 'etcdctl', 'etcdutl'):
                (bindir / name).write_bytes(name.encode())
            with patch.object(builder.subprocess, 'check_output', side_effect=[b'etcd', b'etcdctl', b'etcdutl']):
                self.assertEqual(set(builder.checked_payload('p.pkg', root, builder.PACKAGES['etcd'][1])),
                                 {'etcd', 'etcdctl', 'etcdutl'})
            with patch.object(builder.subprocess, 'check_output', side_effect=[b'etcd', b'wrong']):
                with self.assertRaisesRegex(ValueError, 'etcdctl'):
                    builder.checked_payload('p.pkg', root, builder.PACKAGES['etcd'][1])

    def test_payload_reads_real_archive_with_system_tar(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bindir = root / 'usr/local/bin'
            bindir.mkdir(parents=True)
            archive_path = root / 'fixture.pkg'
            names = builder.PACKAGES['etcd'][1]
            with tarfile.open(archive_path, 'w') as archive:
                for name in names:
                    contents = ('binary:' + name).encode()
                    (bindir / name).write_bytes(contents)
                    info = tarfile.TarInfo('/usr/local/bin/' + name)
                    info.size = len(contents)
                    archive.addfile(info, io.BytesIO(contents))
            self.assertEqual(set(builder.checked_payload(archive_path, root, names)), set(names))
            (bindir / 'etcdctl').write_bytes(b'tampered stage')
            with self.assertRaisesRegex(ValueError, 'etcdctl'):
                builder.checked_payload(archive_path, root, names)

    def test_revision_rejects_missing_or_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            port = Path(d)
            for text in ('', 'PORTREVISION=1\nPORTREVISION=2\n'):
                (port / 'Makefile').write_text(text)
                with self.assertRaises(ValueError):
                    builder.revision(port)

    def test_package_manifest_all_identity_fields_checked(self):
        valid = {'name': 'coreos-etcd36', 'origin': 'devel/etcd36',
                 'version': '3.6.16_2', 'abi': 'FreeBSD:16:amd64', 'prefix': '/usr/local'}
        def verify(manifest):
            with patch.object(builder.subprocess, 'check_output', return_value=json.dumps(manifest).encode()):
                return builder.package_identity('package', valid['name'], valid['origin'],
                                                valid['version'], valid['abi'])
        self.assertEqual(verify(valid), valid)
        for key in valid:
            with self.subTest(field=key):
                changed = dict(valid); changed[key] = 'unexpected'
                with self.assertRaises(ValueError):
                    verify(changed)

    def test_toolchain_file_mutation_and_missing_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in builder.GO_FILES:
                file = root / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(name)
            baseline = builder.toolchain_inputs(root)
            (root / builder.GO_FILES[1]).write_text('different compiler')
            self.assertNotEqual(baseline, builder.toolchain_inputs(root))
            (root / builder.GO_FILES[1]).unlink()
            with self.assertRaises(ValueError):
                builder.toolchain_inputs(root)


if __name__ == '__main__':
    unittest.main()
