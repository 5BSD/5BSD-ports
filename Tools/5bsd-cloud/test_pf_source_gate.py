import json
from pathlib import Path
import tempfile
import unittest

from pf_source_gate import NATIVE_REQUIRED, digest, verify_pf_package, verify_go_package


class SourceGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.package = self.root / 'pf'
        self.package.mkdir()
        (self.package / 'actual.go').write_text('package pf\n')
        self.record = self.root / 'review.json'
        self.proof = {'schema': 1, 'tier': 'freebsd-cgo',
                      'go_files': {'actual.go': digest(self.package / 'actual.go')},
                      'required_tests': sorted(NATIVE_REQUIRED | {'TestExistingJournal'})}
        self.write()

    def write(self):
        self.record.write_text(json.dumps(self.proof))
        self.pin = digest(self.record)

    def verify(self):
        return verify_pf_package(self.package, self.record, self.pin, {'TestExistingJournal'})

    def test_complete_source_only(self):
        self.assertEqual(self.verify(), set(self.proof['required_tests']))

    def test_changed_or_missing_file(self):
        path = self.package / 'actual.go'
        path.write_text('package changed\n')
        with self.assertRaises(ValueError): self.verify()
        path.unlink()
        with self.assertRaises(ValueError): self.verify()

    def test_unreviewed_or_nested_file(self):
        extra = self.package / 'extra_test.go'
        extra.write_text('package pf\n')
        with self.assertRaises(ValueError): self.verify()
        extra.unlink()
        (self.package / 'nested').mkdir()
        (self.package / 'nested' / 'extra.go').write_text('package pf\n')
        with self.assertRaises(ValueError): self.verify()

    def test_symlink(self):
        (self.package / 'alias').symlink_to(self.record)
        with self.assertRaises(ValueError): self.verify()

    def test_missing_native_or_baseline_test(self):
        original = self.proof['required_tests'][:]
        for name in original:
            with self.subTest(name=name):
                self.proof['required_tests'] = [n for n in original if n != name]
                self.write()
                with self.assertRaises(ValueError): self.verify()

    def test_record_change_and_wrong_tier(self):
        self.record.write_text(self.record.read_text() + '\n')
        with self.assertRaises(ValueError): self.verify()
        self.proof['tier'] = 'freebsd-nocgo'
        self.write()
        with self.assertRaises(ValueError): self.verify()

    def test_invalid_paths_or_duplicate_tests(self):
        self.proof['required_tests'].append('TestExistingJournal')
        self.write()
        with self.assertRaises(ValueError): self.verify()
        self.proof['required_tests'].pop()
        self.proof['go_files'] = {'../actual.go': '0' * 64}
        self.write()
        with self.assertRaises(ValueError): self.verify()


class AppSourceGateTests(SourceGateTests):
    def setUp(self):
        super().setUp()
        self.proof['tier'] = 'freebsd-app'
        self.proof['required_tests'] = ['TestNodeCIDRWiring']
        self.write()

    def verify(self):
        return verify_go_package(self.package, self.record, self.pin,
                                 {'TestNodeCIDRWiring'}, 'freebsd-app')

    def test_invalid_paths_or_duplicate_tests(self):
        self.proof['required_tests'].append('TestNodeCIDRWiring')
        self.write()
        with self.assertRaises(ValueError): self.verify()
        self.proof['required_tests'].pop()
        self.proof['go_files'] = {'../actual.go': '0' * 64}
        self.write()
        with self.assertRaises(ValueError): self.verify()

    def test_empty_tests_or_empty_required_rejected(self):
        with self.assertRaises(ValueError):
            verify_go_package(self.package, self.record, self.pin, set(), 'freebsd-app')
        self.proof['required_tests'] = []
        self.write()
        with self.assertRaises(ValueError): self.verify()

    def test_pf_tier_cannot_satisfy_app_gate(self):
        self.proof['tier'] = 'freebsd-cgo'
        self.write()
        with self.assertRaises(ValueError): self.verify()


if __name__ == '__main__':
    unittest.main()
