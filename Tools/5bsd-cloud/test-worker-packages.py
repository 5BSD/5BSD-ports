#!/usr/bin/env python3.12
"""Focused tests for worker package receipt verification and safe install args."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import tarfile
import unittest
from unittest.mock import Mock

from worker_packages import (REQUIRED_PACKAGE_ORIGINS,
                             verified_worker_packages, install_worker_packages,
                             _is_disposable_package_root)
from worker_package_build_provenance import port_inputs


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class WorkerPackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/usr/obj')
        self.base = Path(self.tmp.name)
        self.payload = self.base / 'payload'
        self.payload.mkdir()
        self.ports = self.base / 'ports'
        self.build_provenance = {}
        self.external_input = self.base / 'staged-header.h'
        self.external_input.write_text('typedef int test_t;\n')
        self.records = []
        required = sorted({
            'cri-o', 'kubelet', 'kubeadm', 'kube-proxy', 'ocijail',
            'conmon', 'containernetworking-plugins', 'cri-tools',
        })
        for name in required:
            version = '1.0'
            archive = self.payload / (name + '.pkg')
            manifest = json.dumps({'name': name, 'version': version,
                                   'origin': REQUIRED_PACKAGE_ORIGINS[name],
                                   'abi': 'FreeBSD:16:amd64'}).encode()
            with tarfile.open(archive, 'w') as tar:
                import io
                info = tarfile.TarInfo('+COMPACT_MANIFEST')
                info.size = len(manifest)
                tar.addfile(info, io.BytesIO(manifest))
            self.records.append({'name': name, 'version': version,
                                 'file': archive.name, 'sha256': sha(archive)})
            port = self.ports / REQUIRED_PACKAGE_ORIGINS[name]
            port.mkdir(parents=True)
            (port / 'Makefile').write_text('PORTNAME= ' + name + '\n')
            build_dir = self.base / 'build-reports' / name
            build_dir.mkdir(parents=True)
            builder = build_dir / 'builder.py'
            builder.write_text('builder for ' + name + '\n')
            build_report = build_dir / 'result.json'
            build_record = {
                'result': 'PASS', 'port_inputs': port_inputs(port),
                'package_path': str(archive), 'package_sha256': sha(archive),
                'builder_sha256': sha(builder),
            }
            if name == 'kubelet':
                build_record['inputs_sha256'] = {
                    str(self.external_input): sha(self.external_input)}
            if name == 'cri-o':
                build_record.update({step: 'PASS' for step in
                                     ('checksum', 'patch', 'stage', 'check-plist', 'package')})
                build_record['stage_binary_sha256'] = 'b' * 64
            if name == 'cri-tools':
                build_record['result'] = 'PASS_NATIVE_PACKAGE_LINUX_EXECUTION_AND_GUEST_RUNTIME_PENDING'
                build_record.pop('package_path')
                build_record.pop('package_sha256')
                build_record['package'] = {'path': str(archive), 'sha256': sha(archive)}
            build_report.write_text(json.dumps(build_record))
            port_input_digest = hashlib.sha256(json.dumps(
                port_inputs(port), sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            self.build_provenance[name] = {
                'build_report': str(build_report),
                'build_report_sha256': sha(build_report),
                'builder_sha256': sha(builder),
                'port_inputs_sha256': port_input_digest,
                'package_sha256': sha(archive),
                'result': 'PASS',
            }
        self.payload_tar = self.base / 'payload.tar'
        with tarfile.open(self.payload_tar, 'w') as tar:
            for archive in sorted(self.payload.iterdir()):
                tar.add(archive, arcname='5bsd-worker-packages-r1/' + archive.name)
        self.result = self.base / 'result.json'
        self.helper_copy = self.base / 'worker_package_build_provenance.py'
        self.helper_copy.write_bytes(Path(__file__).with_name(
            'worker_package_build_provenance.py').read_bytes())
        self.crio_helper_copy = self.base / 'crio_build_provenance.py'
        self.crio_helper_copy.write_bytes(Path(__file__).with_name(
            'crio_build_provenance.py').read_bytes())
        provenance = [
            {'name': record['name'], 'version': record['version'],
             'origin': REQUIRED_PACKAGE_ORIGINS[record['name']],
             'sha256': record['sha256'], 'source': str(self.payload / record['file']),
             'binding': 'CURRENT_PORT_BUILD_VERIFIED'}
            for record in self.records
        ]
        self.report = {
            'result': 'OFFLINE_PACKAGE_SET_PREPARED',
            'scope': 'Explicit hash-pinned package dependency identities and ordered install payload',
            'payload_sha256': sha(self.payload_tar),
            'ports_root': str(self.ports),
            'worker_build_provenance_checker_sha256': sha(self.helper_copy),
            'provenance_checker_sha256': sha(self.crio_helper_copy),
            'packages': self.records,
            'package_provenance_schema': 2,
            'package_provenance': provenance,
            'build_provenance': self.build_provenance,
        }
        self.save()

    def tearDown(self):
        self.tmp.cleanup()

    def save(self):
        self.result.write_text(json.dumps(self.report))

    def test_verifies_all_required_package_identities(self):
        paths, evidence = verified_worker_packages(self.result)
        self.assertEqual(len(paths), 8)
        self.assertEqual(len(evidence['packages']), 8)

    def test_verifies_local_ports_copy_against_build_input_receipts(self):
        local = self.base / 'local-ports'
        import shutil
        shutil.copytree(self.ports, local)
        paths, evidence = verified_worker_packages(
            self.result, local_ports_root=local)
        self.assertEqual(len(paths), 8)
        self.assertEqual(len(evidence['packages']), 8)

    def test_rejects_payload_hash_mismatch(self):
        self.report['payload_sha256'] = '0' * 64
        self.save()
        with self.assertRaisesRegex(ValueError, 'payload archive hash mismatch'):
            verified_worker_packages(self.result)

    def test_rejects_missing_package_provenance_coverage(self):
        self.report['package_provenance'].pop()
        self.save()
        with self.assertRaisesRegex(ValueError, 'provenance does not match archive|does not cover exact package set'):
            verified_worker_packages(self.result)

    def test_rejects_unverified_package_claiming_current_build(self):
        del self.report['build_provenance']['kubelet']
        next(x for x in self.report['package_provenance']
             if x['name'] == 'kubelet')['binding'] = 'HASH_PINNED_EXISTING_ARCHIVE'
        self.save()
        with self.assertRaisesRegex(ValueError, 'all required worker packages need current port build provenance'):
            verified_worker_packages(self.result)

    def test_rejects_provenance_archive_digest_drift(self):
        item = next(x for x in self.report['package_provenance']
                    if x['name'] == 'kubelet')
        item['sha256'] = '0' * 64
        self.save()
        with self.assertRaisesRegex(ValueError, 'provenance does not match archive'):
            verified_worker_packages(self.result)

    def test_rejects_unknown_provenance_schema(self):
        self.report['package_provenance_schema'] = 1
        self.save()
        with self.assertRaisesRegex(ValueError, 'schema 2 required'):
            verified_worker_packages(self.result)

    def test_rejects_port_changed_after_package_set_creation(self):
        port = self.ports / REQUIRED_PACKAGE_ORIGINS['kubelet']
        (port / 'Makefile').write_text('PORTNAME= kubelet\nPORTREVISION= 1\n')
        with self.assertRaisesRegex(ValueError, 'current port inputs'):
            verified_worker_packages(self.result)

    def test_rejects_untracked_nested_port_inputs(self):
        port = self.ports / REQUIRED_PACKAGE_ORIGINS['kubelet']
        nested = port / 'scripts'
        nested.mkdir()
        (nested / 'post-build.sh').write_text('changed input\n')
        with self.assertRaisesRegex(ValueError, 'unsupported nested worker port input directory'):
            verified_worker_packages(self.result)

    def test_hashes_nested_files_inputs_by_relative_path(self):
        port = self.ports / REQUIRED_PACKAGE_ORIGINS['ocijail']
        (port / 'files/tests/deeper').mkdir(parents=True)
        (port / 'files/tests/a.cpp').write_text('a\n')
        (port / 'files/tests/deeper/b.cpp').write_text('b\n')
        inputs = port_inputs(port)
        self.assertEqual(list(inputs), sorted(inputs))
        self.assertEqual(inputs['files/tests/a.cpp'], sha(port / 'files/tests/a.cpp'))
        self.assertEqual(inputs['files/tests/deeper/b.cpp'],
                         sha(port / 'files/tests/deeper/b.cpp'))
        (port / 'files/tests/deeper/b.cpp').write_text('changed\n')
        self.assertNotEqual(port_inputs(port), inputs)

    def test_rejects_symlink_and_fifo_in_nested_files_inputs(self):
        port = self.ports / REQUIRED_PACKAGE_ORIGINS['ocijail']
        (port / 'files/tests').mkdir(parents=True)
        outside = self.base / 'outside'
        outside.write_text('x\n')
        link = port / 'files/tests/link'
        link.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'must not contain symlinks'):
            port_inputs(port)
        link.unlink()
        os.mkfifo(port / 'files/tests/pipe')
        with self.assertRaisesRegex(ValueError, 'unsupported special worker port input'):
            port_inputs(port)

    def test_flat_port_map_equals_the_previous_algorithm(self):
        port = self.ports / REQUIRED_PACKAGE_ORIGINS['kubelet']
        (port / 'files').mkdir()
        (port / 'files/patch-a').write_text('a\n')
        (port / 'files/patch-b').write_text('b\n')
        (port / 'distinfo').write_text('d\n')
        (port / 'work').mkdir()
        (port / 'work/ignored').write_text('x\n')
        previous = []
        for path in port.iterdir():
            if path.name in ('.git', 'work'):
                continue
            if path.is_dir():
                previous += [c for c in path.rglob('*') if c.is_file()]
            elif path.is_file():
                previous.append(path)
        expected = {str(p.relative_to(port)): sha(p) for p in sorted(previous)}
        self.assertEqual(port_inputs(port), expected)
        self.assertNotIn('work/ignored', expected)

    def test_rejects_symlinked_directory_under_files(self):
        port = self.ports / REQUIRED_PACKAGE_ORIGINS['ocijail']
        (port / 'files').mkdir()
        outside = self.base / 'outside-dir'
        outside.mkdir()
        (outside / 'x').write_text('x\n')
        (port / 'files/tests').symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'must not contain symlinks'):
            port_inputs(port)

    def test_rejects_symlinked_port_inputs(self):
        port = self.ports / REQUIRED_PACKAGE_ORIGINS['kubelet']
        target = self.base / 'external-input'
        target.write_text('port input\n')
        (port / 'linked-input').symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'must not contain symlinks'):
            verified_worker_packages(self.result)

    def test_rejects_frozen_build_input_drift(self):
        self.external_input.write_text('typedef long test_t;\n')
        with self.assertRaisesRegex(ValueError, 'changed or unavailable frozen input'):
            verified_worker_packages(self.result)

    def test_accepts_pinned_go_toolchain_input(self):
        toolchain_version = Path('/usr/local/go126/VERSION')
        if not toolchain_version.is_file():
            self.skipTest('maintained Go 1.26 toolchain is unavailable')
        receipt = Path(self.build_provenance['kubelet']['build_report'])
        build_report = json.loads(receipt.read_text())
        build_report['frozen_inputs'] = {
            str(toolchain_version): sha(toolchain_version),
        }
        receipt.write_text(json.dumps(build_report))
        self.build_provenance['kubelet']['build_report_sha256'] = sha(receipt)
        self.report['build_provenance'] = self.build_provenance
        self.save()
        self.assertEqual(len(verified_worker_packages(self.result)[0]), 8)

    def test_rejects_retained_builder_drift(self):
        builder = Path(self.report['build_provenance']['kubelet']['build_report']).parent / 'builder.py'
        builder.write_text('changed builder\n')
        with self.assertRaisesRegex(ValueError, 'retained builder'):
            verified_worker_packages(self.result)

    def test_rejects_changed_build_report(self):
        report = Path(self.report['build_provenance']['kubelet']['build_report'])
        report.write_text('{}\n')
        with self.assertRaisesRegex(ValueError, 'build receipt changed'):
            verified_worker_packages(self.result)

    def test_rejects_missing_required_build_report(self):
        del self.report['build_provenance']['kubelet']['build_report']
        self.save()
        with self.assertRaisesRegex(ValueError, 'build report path is missing'):
            verified_worker_packages(self.result)

    def test_rejects_archive_provenance_outside_artifact_roots(self):
        item = next(x for x in self.report['package_provenance']
                    if x['name'] == 'kubelet')
        item['source'] = '/home/user/kubelet.pkg'
        self.save()
        with self.assertRaisesRegex(ValueError, 'outside approved artifact roots'):
            verified_worker_packages(self.result)

    def test_rejects_mutated_package_archive(self):
        (self.payload / 'kubelet.pkg').write_bytes(b'mutated')
        with self.assertRaisesRegex(ValueError, 'package archive hash mismatch'):
            verified_worker_packages(self.result)

    def test_rejects_wrong_package_origin(self):
        archive = self.payload / 'cri-o.pkg'
        manifest = json.dumps({'name': 'cri-o', 'version': '1.0',
                               'origin': 'misc/cri-o',
                               'abi': 'FreeBSD:16:amd64'}).encode()
        with tarfile.open(archive, 'w') as tar:
            import io
            info = tarfile.TarInfo('+COMPACT_MANIFEST')
            info.size = len(manifest)
            tar.addfile(info, io.BytesIO(manifest))
        for record in self.records:
            if record['name'] == 'cri-o':
                record['sha256'] = sha(archive)
        with tarfile.open(self.payload_tar, 'w') as tar:
            for package in sorted(self.payload.iterdir()):
                tar.add(package, arcname='5bsd-worker-packages-r1/' + package.name)
        self.report['payload_sha256'] = sha(self.payload_tar)
        self.save()
        with self.assertRaisesRegex(ValueError, 'manifest origin mismatch: cri-o'):
            verified_worker_packages(self.result)

    def test_rejects_wrong_manifest_identity(self):
        archive = self.payload / 'kubelet.pkg'
        manifest = json.dumps({'name': 'not-kubelet', 'version': '1.0',
                               'abi': 'FreeBSD:16:amd64'}).encode()
        with tarfile.open(archive, 'w') as tar:
            import io
            info = tarfile.TarInfo('+COMPACT_MANIFEST')
            info.size = len(manifest)
            tar.addfile(info, io.BytesIO(manifest))
        self.records[0:0] = []
        for record in self.records:
            if record['name'] == 'kubelet':
                record['sha256'] = sha(archive)
        self.report['payload_sha256'] = sha(self.payload_tar)
        self.save()
        with self.assertRaisesRegex(ValueError, 'selected worker archive differs|package archive hash mismatch|manifest identity mismatch|payload archive disagrees'):
            verified_worker_packages(self.result)

    def test_install_is_rooted_and_scripts_disabled(self):
        root = self.base / 'root'
        root.mkdir()
        pkg_static = self.base / 'pkg-static'
        pkg_static.write_bytes(b'fake static pkg')
        archives = [self.payload / 'kubelet.pkg']
        runner = Mock()
        command = install_worker_packages(pkg_static, root, archives, runner=runner)
        self.assertIn('-r', command)
        self.assertIn(str(root), command)
        self.assertIn('--force', command)
        self.assertIn('--no-scripts', command)
        self.assertEqual(runner.call_args.kwargs['cwd'], str(self.base))

    def test_rejects_symlink_install_root(self):
        real = self.base / 'real'
        real.mkdir()
        link = self.base / 'link'
        link.symlink_to(real)
        with self.assertRaisesRegex(ValueError, 'must not be a symlink'):
            install_worker_packages('/usr/local/sbin/pkg-static', link, [])

    def test_local_workdisk_install_root_requires_mount_and_child_path(self):
        workdisk = self.base.parent / 'mounted-workdisk'
        root = workdisk / 'root'
        self.assertTrue(_is_disposable_package_root(
            root, local_workdisk=workdisk, mount_check=lambda _: True))
        self.assertFalse(_is_disposable_package_root(
            root, local_workdisk=workdisk, mount_check=lambda _: False))
        self.assertFalse(_is_disposable_package_root(
            workdisk, local_workdisk=workdisk, mount_check=lambda _: True))
        self.assertFalse(_is_disposable_package_root(
            Path('/tmp/outside'), local_workdisk=workdisk,
            mount_check=lambda _: True))

    def test_install_removes_only_selected_package_conflicts(self):
        root = self.base / 'root'
        (root / 'usr/local/bin').mkdir(parents=True)
        stale = root / 'usr/local/bin/kubelet'
        stale.write_text('stale')
        unrelated = root / 'usr/local/bin/keep'
        unrelated.write_text('keep')
        archive = self.base / 'paths.pkg'
        with tarfile.open(archive, 'w') as tar:
            info = tarfile.TarInfo('/usr/local/bin/kubelet')
            info.size = 4
            import io
            tar.addfile(info, io.BytesIO(b'new!'))
        runner = Mock()
        install_worker_packages('/usr/local/sbin/pkg-static', root, [archive], runner=runner)
        self.assertFalse(stale.exists())
        self.assertEqual(unrelated.read_text(), 'keep')

    def test_rejects_package_paths_outside_prefix(self):
        root = self.base / 'root'
        root.mkdir()
        archive = self.base / 'paths.pkg'
        with tarfile.open(archive, 'w') as tar:
            info = tarfile.TarInfo('/etc/passwd')
            info.size = 1
            import io
            tar.addfile(info, io.BytesIO(b'x'))
        with self.assertRaisesRegex(ValueError, 'outside /usr/local'):
            install_worker_packages('/usr/local/sbin/pkg-static', root, [archive], runner=Mock())

    def test_cni_install_discards_inherited_unverified_plugins(self):
        root = self.base / 'root'
        cni = root / 'usr/local/libexec/cni'
        cni.mkdir(parents=True)
        (cni / 'stale-plugin').write_text('unverified')
        archive = self.base / 'cni.pkg'
        with tarfile.open(archive, 'w') as tar:
            info = tarfile.TarInfo('usr/local/libexec/cni/bridge')
            info.size = 3
            import io
            tar.addfile(info, io.BytesIO(b'new'))
        install_worker_packages('/usr/local/sbin/pkg-static', root, [archive], runner=Mock())
        self.assertFalse((cni / 'stale-plugin').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
