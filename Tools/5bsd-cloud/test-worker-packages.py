#!/usr/bin/env python3.12
"""Focused tests for worker package receipt verification and safe install args."""
import hashlib
import json
from pathlib import Path
import tempfile
import tarfile
import unittest
from unittest.mock import Mock

from worker_packages import (REQUIRED_PACKAGE_ORIGINS,
                             verified_worker_packages, install_worker_packages)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class WorkerPackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/usr/obj')
        self.base = Path(self.tmp.name)
        self.payload = self.base / 'payload'
        self.payload.mkdir()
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
        self.payload_tar = self.base / 'payload.tar'
        with tarfile.open(self.payload_tar, 'w') as tar:
            for archive in sorted(self.payload.iterdir()):
                tar.add(archive, arcname='5bsd-worker-packages-r1/' + archive.name)
        self.result = self.base / 'result.json'
        provenance = [
            {'name': record['name'], 'version': record['version'],
             'origin': REQUIRED_PACKAGE_ORIGINS[record['name']],
             'sha256': record['sha256'], 'source': '/usr/obj/fixture/' + record['file'],
             'binding': ('CURRENT_PORT_BUILD_VERIFIED'
                         if record['name'] == 'cri-o'
                         else 'HASH_PINNED_EXISTING_ARCHIVE')}
            for record in self.records
        ]
        self.report = {
            'result': 'OFFLINE_PACKAGE_SET_PREPARED',
            'scope': 'Explicit hash-pinned package dependency identities and ordered install payload',
            'payload_sha256': sha(self.payload_tar),
            'packages': self.records,
            'package_provenance_schema': 1,
            'package_provenance': provenance,
            'build_provenance': {'cri-o': {'fixture': True}},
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
        item = next(x for x in self.report['package_provenance']
                    if x['name'] == 'kubelet')
        item['binding'] = 'CURRENT_PORT_BUILD_VERIFIED'
        self.save()
        with self.assertRaisesRegex(ValueError, 'claims current port build provenance'):
            verified_worker_packages(self.result)

    def test_rejects_provenance_archive_digest_drift(self):
        item = next(x for x in self.report['package_provenance']
                    if x['name'] == 'kubelet')
        item['sha256'] = '0' * 64
        self.save()
        with self.assertRaisesRegex(ValueError, 'provenance does not match archive'):
            verified_worker_packages(self.result)

    def test_rejects_unknown_provenance_schema(self):
        self.report['package_provenance_schema'] = 2
        self.save()
        with self.assertRaisesRegex(ValueError, 'schema 1 required'):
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
        with self.assertRaisesRegex(ValueError, 'package archive hash mismatch|manifest identity mismatch|payload archive disagrees'):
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
