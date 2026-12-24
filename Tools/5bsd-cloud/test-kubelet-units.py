#!/usr/bin/env python3.12
"""Check that execution evidence cannot turn missing or failing tests green."""
import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('runner', Path(__file__).with_name('check-kubelet-units.py'))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

def log(*events):
    return '\n'.join(json.dumps(e) for e in events)

class Results(unittest.TestCase):
    def test_package_without_tests(self):
        result = runner.execution_result(log({'Action': 'skip', 'Package': 'fs'}), 0)
        self.assertEqual(result['result'], 'NO_TESTS_RUN')

    def test_all_skipped(self):
        result = runner.execution_result(log({'Action': 'skip', 'Test': 'TestNeedsRoot'}), 0)
        self.assertEqual(result['result'], 'NO_TESTS_RUN')
        self.assertEqual(result['top_level_tests']['skip'], ['TestNeedsRoot'])

    def test_success_preserves_skips_and_excludes_subtest_counts(self):
        result = runner.execution_result(log({'Action': 'pass', 'Test': 'TestOne/case'},
            {'Action': 'pass', 'Test': 'TestOne'}, {'Action': 'skip', 'Test': 'TestRoot'}), 0)
        self.assertEqual(result['result'], 'PASS')
        self.assertEqual(result['top_level_tests']['pass'], ['TestOne'])
        self.assertEqual(result['top_level_tests']['skip'], ['TestRoot'])

    def test_failure_overrides_passes(self):
        rows = log({'Action': 'pass', 'Test': 'TestOne'})
        self.assertEqual(runner.execution_result(rows, 1)['result'], 'FAIL')
        rows += '\n' + log({'Action': 'fail', 'Test': 'TestTwo'})
        self.assertEqual(runner.execution_result(rows, 0)['result'], 'FAIL')

    def test_compile_error_is_failure(self):
        self.assertEqual(runner.execution_result('undefined symbol\n', 1)['result'], 'FAIL')

if __name__ == '__main__':
    unittest.main()
