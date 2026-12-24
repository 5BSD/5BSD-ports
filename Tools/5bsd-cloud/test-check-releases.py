#!/usr/bin/env python3.12
import importlib.util
from pathlib import Path
import unittest
spec = importlib.util.spec_from_file_location('releases', Path(__file__).with_name('check-releases.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def row(tag, digit):
    return digit * 40 + '\trefs/tags/' + tag + '\n'

class ReleaseSelection(unittest.TestCase):
    def test_numeric_patch_order_and_prerelease_exclusion(self):
        data = row('v1.36.9', '1') + row('v1.36.10', '2') + row('v1.36.11-rc.1', '3') + row('v1.37.0', '4')
        r = m.select_release(data, 'v1.36.9')
        self.assertEqual((r['latest_tag'], r['latest_commit'], r['status']), ('v1.36.10', '2' * 40, 'UPDATE_AVAILABLE'))
    def test_annotated_tag_uses_commit_not_tag_object(self):
        for data in [row('v3.6.15', '1') + row('v3.6.15^{}', '2'), row('v3.6.15^{}', '2') + row('v3.6.15', '1')]:
            r = m.select_release(data, 'v3.6.15')
            self.assertEqual(r['latest_commit'], '2' * 40)
            self.assertEqual(r['baseline_commit'], '2' * 40)
            self.assertEqual(r['status'], 'UNCHANGED')
    def test_lightweight_tag(self):
        self.assertEqual(m.select_release(row('v1.36.0', 'a'), 'v1.36.0')['latest_commit'], 'a' * 40)
    def test_baseline_must_exist(self):
        with self.assertRaises(ValueError): m.select_release(row('v1.36.2', 'a'), 'v1.36.1')
    def test_ambiguous_target_rejected(self):
        with self.assertRaises(ValueError): m.select_release(row('v1.36.1', 'a') + row('v1.36.1', 'b'), 'v1.36.1')
    def test_peeled_only_rejected(self):
        with self.assertRaises(ValueError): m.select_release(row('v1.36.1^{}', 'a'), 'v1.36.1')
    def test_malformed_rows_rejected(self):
        for data in ['broken', 'bad refs/tags/v1.36.1', 'a' * 40 + ' refs/heads/main']:
            with self.subTest(data=data), self.assertRaises(ValueError): m.select_release(data, 'v1.36.1')
    def test_invalid_baseline_rejected(self):
        for version in ['1.36.1', 'v1.36.1-rc.0', 'v01.36.1']:
            with self.subTest(version=version), self.assertRaises(ValueError): m.select_release('', version)

if __name__ == '__main__': unittest.main()
