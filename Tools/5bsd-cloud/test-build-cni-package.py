#!/usr/bin/env python3.12
"""Offline safety tests for the maintained CNI package builder."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('build_cni_package', HERE / 'build-cni-package.py')
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)


class CNIBuilderTests(unittest.TestCase):
    def test_finds_single_package_under_private_work_tree(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as tmp:
            root = Path(tmp)
            port = root / 'ports/net/containernetworking-plugins'
            pkgdir = root / 'workdirs' / str(port).lstrip('/') / 'work/pkg'
            pkgdir.mkdir(parents=True)
            package = pkgdir / 'cni.pkg'
            package.write_bytes(b'package')
            self.assertEqual(BUILDER.package_archive(root, port), package)

    def test_rejects_ambiguous_or_missing_packages(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as tmp:
            root = Path(tmp)
            port = root / 'ports/net/containernetworking-plugins'
            pkgdir = root / 'workdirs' / str(port).lstrip('/') / 'work/pkg'
            pkgdir.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                BUILDER.package_archive(root, port)
            (pkgdir / 'one.pkg').write_bytes(b'one')
            (pkgdir / 'two.pkg').write_bytes(b'two')
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                BUILDER.package_archive(root, port)

    def test_rejects_symlink_package_archive(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as tmp:
            root = Path(tmp)
            port = root / 'ports/net/containernetworking-plugins'
            pkgdir = root / 'workdirs' / str(port).lstrip('/') / 'work/pkg'
            pkgdir.mkdir(parents=True)
            target = root / 'outside.pkg'
            target.write_bytes(b'package')
            (pkgdir / 'link.pkg').symlink_to(target)
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                BUILDER.package_archive(root, port)


    def test_target_detects_drift_during_final_package(self):
        with mock.patch.object(BUILDER, 'port_inputs', side_effect=[{'x': 'old'}, {'x': 'new'}]), mock.patch.object(BUILDER, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'changed during'):
                BUILDER.run_checked_target('port', {'x': 'old'}, ['make', 'package'], {}, 'log')
            run.assert_called_once()

    def test_target_rejects_prior_drift_before_execution(self):
        with mock.patch.object(BUILDER, 'port_inputs', return_value={'x': 'new'}), mock.patch.object(BUILDER, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'changed before'):
                BUILDER.run_checked_target('port', {'x': 'old'}, ['make', 'package'], {}, 'log')
            run.assert_not_called()

    def test_target_stable_and_command_failure(self):
        with mock.patch.object(BUILDER, 'port_inputs', return_value={'x': 'old'}), mock.patch.object(BUILDER, 'run') as run:
            BUILDER.run_checked_target('port', {'x': 'old'}, ['make', 'package'], {}, 'log')
            run.assert_called_once()
        with mock.patch.object(BUILDER, 'port_inputs', return_value={'x': 'old'}), mock.patch.object(BUILDER, 'run', side_effect=RuntimeError('tool failure')):
            with self.assertRaisesRegex(RuntimeError, 'tool failure'):
                BUILDER.run_checked_target('port', {'x': 'old'}, ['make', 'package'], {}, 'log')


    def test_package_identity_requires_selected_version_and_origin(self):
        manifest = {'origin': 'net/containernetworking-plugins', 'version': '0.6_39'}
        BUILDER.verify_package_identity(manifest, '0.6_39')
        for bad in ({'origin': 'net/containernetworking-plugins', 'version': '0.6_38'},
                    {'origin': 'net/containernetworking-plugins'},
                    {'origin': 'other', 'version': '0.6_39'}, None):
            with self.subTest(manifest=bad), self.assertRaises(ValueError):
                BUILDER.verify_package_identity(bad, '0.6_39')
        with self.assertRaises(ValueError):
            BUILDER.verify_package_identity(manifest, '')


if __name__ == '__main__':
    unittest.main()
