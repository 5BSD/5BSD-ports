#!/usr/bin/env python3.12
"""Offline regression tests for the k9s bounded Go test selection."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('check', Path(__file__).with_name('check-k9s-test-target.py'))
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class K9sTestTarget(unittest.TestCase):
    def makefile(self, targets=checker.REQUIRED_TARGETS, count=True):
        text = 'GO_TESTTARGET=\t'+' '.join(targets)+'\n'
        if count:
            text += 'GO_TESTFLAGS+=\t-count=1\n'
        return text

    def test_exact_bounded_test_set(self):
        self.assertEqual(checker.parse_targets(self.makefile()), checker.REQUIRED_TARGETS)

    def test_rejects_unbounded_or_incomplete_test_targets(self):
        for targets in (('./...',), ('./internal/port',), checker.REQUIRED_TARGETS+('./...',)):
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                checker.parse_targets(self.makefile(targets))

    def test_requires_uncached_test_runs(self):
        with self.assertRaisesRegex(ValueError, '-count=1'):
            checker.parse_targets(self.makefile(count=False))

    def test_every_selected_package_has_upstream_test_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            for target in checker.REQUIRED_TARGETS:
                package = source/target.removeprefix('./')
                package.mkdir(parents=True)
                (package/'unit_test.go').write_text('package fixture\n')
            self.assertTrue(checker.check_source(source, checker.REQUIRED_TARGETS))
            (source/'internal/client/unit_test.go').unlink()
            with self.assertRaisesRegex(ValueError, 'internal/client'):
                checker.check_source(source, checker.REQUIRED_TARGETS)


if __name__ == '__main__':
    unittest.main(verbosity=2)
