import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from worker_mtree import write_root_ownership_mtree

class PackageParentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'root'; self.root.mkdir(); self.root.chmod(0o755)
        (self.root / 'etc').mkdir()
        gid = (self.root / 'etc').stat().st_gid
        (self.root / 'etc/master.passwd').write_text(f'root:*:{os.getuid()}:{gid}::0:0:root:/root:/bin/sh\n')
        (self.root / 'etc/group').write_text(f'wheel:*:{gid}:root\n')
        (self.root / 'etc/master.passwd').chmod(0o600)
        (self.root / 'usr/local/bin').mkdir(parents=True)
        (self.root / 'usr/local/bin/demo').write_text('demo')
        self.metalog = Path(self.tmp.name) / 'METALOG'
        self.metalog.write_text('. type=dir uname=root gname=wheel mode=0755\n./etc type=dir uname=root gname=wheel mode=0755\n./etc/master.passwd type=file uname=root gname=wheel mode=0600\n./etc/group type=file uname=root gname=wheel mode=0644\n')
        self.out = Path(self.tmp.name) / 'out'
        self.owner = (os.getuid(), gid)
    def tearDown(self): self.tmp.cleanup()
    def run_mtree(self, explicit=None):
        records = {'usr/local/bin/demo': self.owner}
        kinds = {'usr/local/bin/demo': 'file'}
        modes = {'usr/local/bin/demo': 0o644}
        if explicit:
            records['usr/local/bin'], kinds['usr/local/bin'], modes['usr/local/bin'] = explicit
        flags = {name: '' for name in records}
        with patch('worker_mtree.package_archive_owners', return_value=(records, kinds, modes, flags, {})):
            write_root_ownership_mtree(self.root, self.metalog, self.root/'etc/master.passwd', self.root/'etc/group', [], set(), self.out)
    def test_required_parents_are_accepted(self):
        self.run_mtree()
        self.assertIn('./usr/local/bin type=dir', self.out.read_text())
    def test_unreferenced_sibling_is_rejected(self):
        (self.root/'usr/local/other').mkdir()
        with self.assertRaisesRegex(ValueError, 'no authoritative owner: usr/local/other'): self.run_mtree()
    def test_wrong_mode_is_rejected(self):
        (self.root/'usr/local/bin').chmod(0o777)
        with self.assertRaisesRegex(ValueError, 'implicit package parent must be a 0755 directory'): self.run_mtree()
    def test_symlink_parent_is_rejected(self):
        (self.root/'usr/local/bin/demo').unlink(); (self.root/'usr/local/bin').rmdir()
        (self.root/'usr/local/bin').symlink_to('/tmp')
        with self.assertRaises(ValueError): self.run_mtree()
    def test_wrong_owner_is_rejected(self):
        original = Path.lstat
        target = self.root / 'usr/local/bin'
        def changed(path):
            info = original(path)
            if path == target:
                return SimpleNamespace(st_mode=info.st_mode, st_uid=info.st_uid + 1, st_gid=info.st_gid)
            return info
        with patch.object(Path, 'lstat', changed), self.assertRaisesRegex(ValueError, 'owner disagrees'):
            self.run_mtree()
    def test_explicit_metadata_takes_precedence(self):
        with self.assertRaisesRegex(ValueError, 'mode disagrees'):
            self.run_mtree((self.owner, 'dir', 0o700))

if __name__ == '__main__': unittest.main()
