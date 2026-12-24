#!/usr/bin/env python3.12
"""Tests of the ocijail builder's resource-domain header check and shipped-binary scan (E5-0)."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import re
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-ocijail-package.py'))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class RdomHeader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'staged/sys').mkdir(parents=True)
        self.header = self.root / 'staged/sys/rdom.h'
        self.header.write_text('#define RDOM_VERSION 1\n')
        self.source = self.root / 'rdom.h'
        self.source.write_text('#define RDOM_VERSION 1\n')

    def validate(self):
        with patch.object(Path, 'is_relative_to', return_value=True):
            return b.validate_rdom_include_root(self.root / 'staged', self.source)

    def test_matching_header_is_accepted(self):
        self.assertEqual(self.validate(), self.header.resolve())

    def test_stale_header_is_refused(self):
        self.header.write_text('#define RDOM_VERSION 0\n')
        with self.assertRaisesRegex(ValueError, 'stale header'):
            self.validate()

    def test_missing_header_is_refused(self):
        self.header.unlink()
        with self.assertRaises(FileNotFoundError):
            self.validate()

    def test_root_outside_usr_obj_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'under /usr/obj'):
            b.validate_rdom_include_root(self.root / 'staged', self.source)

    def test_only_rdom_h_is_staged_privately(self):
        (self.root / 'staged/sys/types.h').write_text('shadow')
        work = self.root / 'work'
        work.mkdir()
        private = b.stage_rdom_include(self.header, work)
        self.assertEqual([p.name for p in (private / 'sys').iterdir()], ['rdom.h'])

    def test_shipped_binary_scan(self):
        clean = self.root / 'ocijail'
        clean.write_bytes(b'ELF resources rdom sweep')
        b.scan_shipped_binary(clean)
        for marker in b.FORBIDDEN_IN_SHIPPED:
            clean.write_bytes(b'ELF ' + marker + b' ELF')
            with self.assertRaisesRegex(ValueError, 'test-build code'):
                b.scan_shipped_binary(clean)

    def test_every_test_define_of_the_port_is_scanned(self):
        # Red before E5-3 review 1 M2: OCIJAIL_TEST_SKIP_RDOM_MEMORY_POLICY was in
        # rdom_apply.cpp and not in FORBIDDEN_IN_SHIPPED.
        files = Path(__file__).resolve().parents[2] / 'sysutils/ocijail/files'
        sources = [*sorted((files / 'rdom').iterdir()), *sorted(files.glob('patch-*')),
                   files.parent / 'Makefile']
        defines = set()
        for source in sources:
            defines.update(re.findall(rb'OCIJAIL_TEST_[A-Z0-9_]+', source.read_bytes()))
        # The environment variables the fault-point build reads are not defines.
        defines -= {b'OCIJAIL_TEST_RDOM_FAULT', b'OCIJAIL_TEST_RETIRE_FAIL_ONCE',
                    b'OCIJAIL_TEST_CXXFLAGS'}
        missing = sorted(d.decode() for d in defines if d not in b.FORBIDDEN_IN_SHIPPED)
        self.assertEqual(missing, [])
        self.assertIn(b'OCIJAIL_TEST_SKIP_RDOM_MEMORY_POLICY', b.FORBIDDEN_IN_SHIPPED)


if __name__ == '__main__':
    unittest.main()
