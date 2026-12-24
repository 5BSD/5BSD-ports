#!/usr/bin/env python3.12
"""Tests for rejecting stale worker package versions before set creation."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from worker_package_freshness import (
    check_port_package,
    port_input_sha256,
    should_check_port,
)


class WorkerPackageFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.port = self.root / 'sysutils' / 'cri-o'
        self.port.mkdir(parents=True)
        (self.port / 'Makefile').write_text('PORTNAME= cri-o\n')
        (self.port / 'files').mkdir()
        (self.port / 'files' / 'patch-one').write_text('patch\n')

    def tearDown(self):
        self.temp.cleanup()

    def test_required_runtime_archive_is_checked_even_from_pkg_cache(self):
        self.assertTrue(should_check_port('cri-o', Path('/var/cache/pkg/cri-o.pkg')))
        self.assertTrue(should_check_port('cri-o', Path('/usr/obj/cri-o.pkg')))
        self.assertFalse(should_check_port('zlib', Path('/var/cache/pkg/zlib.pkg')))
        self.assertTrue(should_check_port('zlib', Path('/usr/obj/zlib.pkg')))

    def test_accepts_only_current_port_pkgname(self):
        with mock.patch('worker_package_freshness.subprocess.check_output',
                        return_value='cri-o-1.36.0_32\n') as run:
            result = check_port_package('cri-o', '1.36.0_32', self.port)
        self.assertEqual(result['pkgname'], 'cri-o-1.36.0_32')
        self.assertEqual(result['check'], 'VERSION_FRESHNESS_ONLY_NOT_BUILD_PROVENANCE')
        self.assertEqual(len(result['port_input_sha256']), 64)
        self.assertEqual(run.call_args.args[0][-2:], ['-V', 'PKGNAME'])

    def test_rejects_stale_package_version(self):
        with mock.patch('worker_package_freshness.subprocess.check_output',
                        return_value='cri-o-1.36.0_32\n'):
            with self.assertRaisesRegex(ValueError, 'stale custom package cri-o'):
                check_port_package('cri-o', '1.36.0_31', self.port)

    def test_static_input_digest_tracks_mode_and_symlink_target(self):
        target = self.port / 'files' / 'target-a'
        target.write_text('same bytes\n')
        link = self.port / 'files' / 'patch-link'
        link.symlink_to('target-a')
        initial = port_input_sha256(self.port)
        link.unlink()
        link.symlink_to('target-b')
        self.assertNotEqual(port_input_sha256(self.port), initial)
        link.unlink()
        link.symlink_to('target-a')
        (self.port / 'files' / 'patch-one').chmod(0o755)
        self.assertNotEqual(port_input_sha256(self.port), initial)

    def test_missing_port_makefile_fails(self):
        (self.port / 'Makefile').unlink()
        with self.assertRaisesRegex(ValueError, 'unavailable custom package port'):
            check_port_package('cri-o', '1.36.0_32', self.port)


if __name__ == '__main__':
    unittest.main(verbosity=2)
