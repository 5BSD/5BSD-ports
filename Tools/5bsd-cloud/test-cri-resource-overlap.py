#!/usr/bin/env python3.12
"""Check overlap evidence/failure handling locally, without touching a guest."""
import ast
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
from threading import Barrier
import time
from types import SimpleNamespace
import unittest


class OverlapEvidenceTest(unittest.TestCase):
    def exercise(self, mode):
        source = Path(__file__).with_name('guest-cri-cpu-update.py')
        tree = ast.parse(source.read_text())
        # Import only this helper: guest script top-level code changes services.
        function = next(node for node in tree.body
                        if isinstance(node, ast.FunctionDef)
                        and node.name == 'overlapping_updates')
        code = compile(ast.Module(body=[function], type_ignores=[]), str(source), 'exec')
        record = {'operations': []}
        saves = []
        # Make the mocked RPCs overlap by construction. A short sleep alone
        # makes the timing assertion flaky when the host is heavily loaded.
        invoke_barrier = Barrier(4)

        def invoke(command, **kwargs):
            invoke_barrier.wait(timeout=30)
            time.sleep(0.03)
            if mode == 'timeout':
                raise subprocess.TimeoutExpired(command, 180, output=b'partial', stderr=b'deadline')
            if mode == 'launch-error':
                raise OSError('injected launch failure')
            return SimpleNamespace(returncode=1 if mode == 'reject' else 0, stdout='', stderr='')

        namespace = dict(ThreadPoolExecutor=ThreadPoolExecutor, Barrier=Barrier,
                         time=time, subprocess=SimpleNamespace(run=invoke,
                             TimeoutExpired=subprocess.TimeoutExpired),
                         cri=['crictl'], record=record,
                         save=lambda: saves.append(len(record['operations'])))
        exec(code, namespace)
        if mode == 'success':
            self.assertEqual(len(namespace['overlapping_updates']('fixture')), 4)
        else:
            with self.assertRaisesRegex(AssertionError, 'overlapping update RPC failed'):
                namespace['overlapping_updates']('fixture')
        self.assertEqual(saves, [4])
        self.assertEqual(len(record['operations']), 4)
        self.assertEqual([item['cpus'] for item in record['operations']], ['0', '1', '0', '1'])
        for item in record['operations']:
            self.assertGreaterEqual(item['finished_monotonic'], item['started_monotonic'])
            if mode == 'timeout':
                self.assertTrue(item['timeout'])
                self.assertEqual(item['stdout'], 'partial')
            if mode == 'launch-error':
                self.assertIn('injected launch failure', item['error'])

    def test_success_records_all_outcomes(self):
        self.exercise('success')

    def test_rejection_records_all_outcomes(self):
        self.exercise('reject')

    def test_timeout_preserves_partial_evidence(self):
        self.exercise('timeout')

    def test_launch_failure_records_all_outcomes(self):
        self.exercise('launch-error')


if __name__ == '__main__':
    unittest.main()
