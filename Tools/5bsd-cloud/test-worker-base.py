#!/usr/bin/env python3.12
"""Tests for staged-only worker base filesystem assembly."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from worker_base import STAGED_BASE_DIRECTORIES, copy_staged_base


class WorkerBaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stage = self.root / 'stage'
        self.image = self.root / 'image'
        self.stage.mkdir()
        self.image.mkdir()
        for directory in STAGED_BASE_DIRECTORIES:
            (self.stage / directory).mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_copies_system_libraries_from_the_verified_stage(self):
        staged = self.stage / 'usr/lib/libc.so.7'
        staged.write_bytes(b'staged-libc')
        (self.stage / 'usr/lib/libthr.so.3').symlink_to('libthr.so.3.0')
        (self.stage / 'usr/lib/libthr.so.3.0').write_bytes(b'staged-libthr')
        (self.stage / 'usr/sbin/sshd').write_bytes(b'staged-sshd')

        def copy(src, dst):
            Path(dst).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            Path(dst).chmod(Path(src).stat().st_mode & 0o777)
            return str(dst)

        copy_staged_base(self.stage, self.image, copy)

        self.assertEqual((self.image / 'usr/lib/libc.so.7').read_bytes(), b'staged-libc')
        self.assertTrue((self.image / 'usr/lib/libthr.so.3').is_symlink())
        self.assertEqual(os.readlink(self.image / 'usr/lib/libthr.so.3'), 'libthr.so.3.0')
        self.assertEqual((self.image / 'usr/lib/libthr.so.3.0').read_bytes(), b'staged-libthr')
        self.assertEqual((self.image / 'usr/sbin/sshd').read_bytes(), b'staged-sshd')

    def test_preserves_preexisting_oci_content_outside_staged_paths(self):
        oci_file = self.image / 'usr/local/bin/oci-runtime'
        oci_file.parent.mkdir(parents=True)
        oci_file.write_bytes(b'oci-payload')
        for directory in STAGED_BASE_DIRECTORIES:
            (self.stage / directory).mkdir(parents=True, exist_ok=True)

        copy_staged_base(self.stage, self.image, shutil.copy2)

        self.assertEqual(oci_file.read_bytes(), b'oci-payload')

    def test_missing_stage_tree_fails_closed(self):
        shutil.rmtree(self.stage / 'usr/lib')
        with self.assertRaises(FileNotFoundError):
            copy_staged_base(self.stage, self.image, shutil.copy2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
