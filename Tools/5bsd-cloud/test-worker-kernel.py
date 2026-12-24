#!/usr/bin/env python3.12
import hashlib
import importlib.util
import shutil
from pathlib import Path
import tempfile
import unittest

MODULE = Path(__file__).with_name('worker_kernel.py')
spec = importlib.util.spec_from_file_location('worker_kernel', MODULE)
worker_kernel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker_kernel)

class StagedKernelTree(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/usr/obj')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.stage = self.base / 'stage'
        self.source = self.stage / 'boot/kernel'
        self.source.mkdir(parents=True)
        (self.source / 'kernel').write_bytes(b'GENERIC staged kernel\x00')
        (self.source / 'pf.ko').write_bytes(b'matched PF module')
        (self.source / 'linker.hints').write_bytes(b'matched linker hints')
        self.root = self.base / 'image-root'
        (self.root / 'boot/kernel').mkdir(parents=True)
        (self.root / 'boot/kernel/kernel').write_bytes(b'foreign OCI kernel')
        (self.root / 'boot/kernel/stale.ko').write_bytes(b'ABI-mismatched stale module')

    def test_replaces_entire_oci_kernel_tree_and_records_hash(self):
        evidence = worker_kernel.copy_staged_kernel_tree(self.stage, self.root)
        target = self.root / 'boot/kernel'
        self.assertEqual((target/'kernel').read_bytes(), b'GENERIC staged kernel\x00')
        self.assertEqual((target/'pf.ko').read_bytes(), b'matched PF module')
        self.assertEqual((target/'linker.hints').read_bytes(), b'matched linker hints')
        self.assertFalse((target/'stale.ko').exists())
        self.assertEqual(evidence['sha256'], hashlib.sha256((target/'kernel').read_bytes()).hexdigest())
        self.assertEqual(evidence['files'], ['kernel', 'linker.hints', 'pf.ko'])

    def test_rejects_symlink_kernel(self):
        kernel = self.source/'kernel'; kernel.unlink()
        outside = self.base/'foreign-kernel'; outside.write_bytes(b'foreign kernel')
        kernel.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            worker_kernel.copy_staged_kernel_tree(self.stage, self.root)

    def test_preserves_safe_in_tree_module_alias(self):
        (self.source/'alias.ko').symlink_to('pf.ko')
        evidence = worker_kernel.copy_staged_kernel_tree(self.stage, self.root)
        self.assertTrue((self.root/'boot/kernel/alias.ko').is_symlink())
        self.assertEqual((self.root/'boot/kernel/alias.ko').readlink(), Path('pf.ko'))
        self.assertEqual(evidence['symlinks'], [('alias.ko', 'pf.ko')])

    def test_rejects_symlink_escape_inside_kernel_tree(self):
        outside = self.base/'foreign-kernel'; outside.write_bytes(b'foreign module')
        (self.source/'evil.ko').symlink_to(self.base/'foreign-kernel')
        with self.assertRaisesRegex(ValueError, 'escapes kernel tree'):
            worker_kernel.copy_staged_kernel_tree(self.stage, self.root)

    def test_rejects_source_outside_obj(self):
        with self.assertRaisesRegex(ValueError, 'under /usr/obj'):
            worker_kernel.copy_staged_kernel_tree(Path('/tmp'), self.root)

    def test_accepts_source_under_mounted_local_workdisk(self):
        local = self.base / 'mounted-workdisk'
        stage = local / 'stage'
        source = stage / 'boot/kernel'
        source.mkdir(parents=True)
        (source / 'kernel').write_bytes(b'GENERIC local staged kernel')
        (source / 'pf.ko').write_bytes(b'local PF module')
        evidence = worker_kernel.copy_staged_kernel_tree(
            stage, self.root, local_workdisk=local,
            mount_check=lambda path: path == local)
        self.assertEqual((self.root/'boot/kernel/kernel').read_bytes(),
                         b'GENERIC local staged kernel')
        self.assertEqual(evidence['files'], ['kernel', 'pf.ko'])
        with self.assertRaisesRegex(ValueError, 'mounted local work disk'):
            worker_kernel.copy_staged_kernel_tree(
                stage, self.root, local_workdisk=local,
                mount_check=lambda _: False)

    def test_replaces_boot_symlink_without_following_it(self):
        outside = self.base/'outside'; outside.mkdir()
        (outside/'kernel').mkdir(); (outside/'kernel/foreign').write_bytes(b'unchanged')
        boot = self.root/'boot'; shutil.rmtree(boot); boot.symlink_to(outside, target_is_directory=True)
        worker_kernel.copy_staged_kernel_tree(self.stage, self.root)
        self.assertEqual((outside/'kernel/foreign').read_bytes(), b'unchanged')
        self.assertTrue((self.root/'boot/kernel/pf.ko').is_file())

if __name__ == '__main__':
    unittest.main()
