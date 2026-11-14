#!/usr/bin/env python3.12
"""Exercise staged ELF evidence rejection without building or booting a guest."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('checker', Path(__file__).with_name('check-staged-elf-payload.py'))
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'stage'
        self.root.mkdir()
        self.binary = self.root / 'binary'
        self.debug = self.root / 'debug'
        self.binary.write_bytes(b'example binary')
        self.debug.write_bytes(b'example debug')
        self.audit = self.root / 'audit.json'
        self.data = {'status': 'passed', 'pairs': {'/bin/example': {
            'binary': str(self.binary), 'debug': str(self.debug),
            'binary_sha256': checker.digest(self.binary),
            'debug_sha256': checker.digest(self.debug)}}}

    def run_audit(self):
        self.audit.write_text(json.dumps(self.data))
        return checker.verify(self.root, [self.audit])

    def test_matching(self):
        records, checked = self.run_audit()
        self.assertEqual(len(checked), 2)
        self.assertEqual(records[str(self.audit)]['pairs'], 1)

    def test_changed_payloads(self):
        for path in (self.binary, self.debug):
            with self.subTest(path=path):
                saved = path.read_bytes()
                path.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                    self.run_audit()
                path.write_bytes(saved)

    def test_missing_payload(self):
        self.debug.unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_audit()

    def test_symlink_escape(self):
        outside = self.root.parent / 'outside'
        outside.write_bytes(self.debug.read_bytes())
        self.debug.unlink()
        self.debug.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'outside staged root'):
            self.run_audit()

    def test_empty_or_failed(self):
        self.data['status'] = 'failed'
        with self.assertRaises(ValueError):
            self.run_audit()
        self.data.update(status='passed', pairs={})
        with self.assertRaises(ValueError):
            self.run_audit()

    def test_missing_hash(self):
        del self.data['pairs']['/bin/example']['debug_sha256']
        with self.assertRaises(KeyError):
            self.run_audit()

    def test_audit_escape(self):
        self.audit = self.root.parent / 'outside.json'
        with self.assertRaisesRegex(ValueError, 'audit outside'):
            self.run_audit()


if __name__ == '__main__':
    unittest.main()
