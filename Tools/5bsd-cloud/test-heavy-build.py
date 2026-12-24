#!/usr/bin/env python3.12
"""Offline tests: no lockf, /dev/pf, guests or builds are invoked."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('heavy', Path(__file__).with_name('run-heavy-build.py'))
h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.request = {'token': 'identity', 'command': ['fake-build', 'literal;no-shell'], 'cwd': '/tmp',
                        'command_umask': 0o022,
                        'source': '/source', 'source_state': {'head': 'a'}, 'lock': h.LOCK, 'lockf': '/usr/bin/lockf',
                        'inputs_sha256': {str(Path(h.__file__)): h.digest(h.__file__)}}
        self.clock = 0
        self.calls = []

    def sleep(self, seconds):
        self.assertLessEqual(seconds, 10); self.clock += seconds

    def launch(self, command, log, code=0):
        self.calls.append(command)
        self.assertEqual(command[:5], ['/usr/bin/lockf', '-k', '-t', '0', h.LOCK])
        def current_umask():
            mask = os.umask(0)
            os.umask(mask)
            return mask
        def run(command, cwd):
            self.assertEqual(cwd, '/tmp')
            self.assertEqual(current_umask(), 0o022)
            return SimpleNamespace(returncode=code)
        previous_umask = os.umask(0o077)
        try:
            with patch.object(h, 'source_state', return_value={'head': 'a'}), patch.object(h.subprocess, 'run', side_effect=run) as child:
                rc = h.entered(command[-4], int(command[-3]), command[-2], command[-1])
                child.assert_called_once_with(self.request['command'], cwd='/tmp')
                self.assertEqual(current_umask(), 0o077)
                return rc
        finally:
            os.umask(previous_umask)

    def queue(self, launcher, timeout=30):
        return h.run_queue(self.work, self.request, timeout, launcher=launcher,
                           monotonic=lambda: self.clock, sleep=self.sleep)

    def test_nonfinite_wait_and_poll_rejected(self):
        for timeout, interval in ((float('nan'), 10), (float('inf'), 10), (10, float('nan')), (10, float('inf'))):
            with self.assertRaisesRegex(ValueError, 'deadline'):
                h.run_queue(self.work, self.request, timeout, interval, launcher=lambda c,l: self.fail('launched'))

    def test_contention_then_acquisition(self):
        attempts = []
        def launch(command, log):
            attempts.append(command)
            return 75 if len(attempts) == 1 else self.launch(command, log)
        result = self.queue(launch)
        self.assertEqual(result['result'], 'PASS'); self.assertEqual(len(attempts), 2)
        self.assertEqual(self.clock, 10)

    def test_child_75_is_not_contention_and_never_retried(self):
        result = self.queue(lambda c, l: self.launch(c, l, 75))
        self.assertEqual(result['result'], 'FAIL_ENTERED'); self.assertEqual(len(self.calls), 1)
        self.assertEqual(result['child']['exit_code'], 75)

    def test_deadline_no_last_late_attempt(self):
        calls = []
        result = self.queue(lambda c, l: calls.append(c) or 75, timeout=13)
        self.assertEqual(result['result'], 'WAIT_TIMEOUT'); self.assertEqual(len(calls), 2)
        self.assertEqual(self.clock, 13)

    def test_marker_failure_no_command_no_retry(self):
        def launch(command, log):
            (self.work / 'entered-1.json').mkdir()
            with patch.object(h.subprocess, 'run') as child:
                rc = h.entered(command[-4], 1, command[-2], command[-1]); child.assert_not_called()
            self.assertEqual(rc, 74)
            return rc
        result = self.queue(launch)
        self.assertEqual(result['result'], 'FAIL_ENTERED'); self.assertEqual(len(result['attempts']), 1)

    def test_source_drift_after_lock_never_executes(self):
        def launch(command, log):
            with patch.object(h, 'source_state', return_value={'head': 'changed'}), patch.object(h.subprocess, 'run') as child:
                rc = h.entered(command[-4], 1, command[-2], command[-1]); child.assert_not_called(); return rc
        result = self.queue(launch)
        self.assertEqual(result['result'], 'FAIL_ENTERED')
        self.assertIn('source changed', result['child']['error'])

    def test_no_source_checks_inputs_and_executes_without_checkout(self):
        self.request['source'] = None
        self.request['source_state'] = None
        def launch(command, log):
            with patch.object(h, 'source_state', side_effect=AssertionError('unrelated checkout inspected')) as source, patch.object(h.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as child:
                rc = h.entered(command[-4], 1, command[-2], command[-1])
                source.assert_not_called()
                child.assert_called_once_with(self.request['command'], cwd='/tmp')
                return rc
        self.assertEqual(self.queue(launch)['result'], 'PASS')

    def test_exit_zero_without_entry_is_not_success(self):
        self.assertEqual(self.queue(lambda c,l: 0)['result'], 'FAIL_NOT_ENTERED')

    def test_input_drift_prevents_command(self):
        self.request['source'] = None
        self.request['source_state'] = None
        payload = self.work / 'input'; payload.write_text('before')
        self.request['inputs_sha256'][str(payload)] = h.digest(payload)
        payload.write_text('after')
        def launch(command, log):
            with patch.object(h.subprocess, 'run') as child:
                rc = h.entered(command[-4], 1, command[-2], command[-1]); child.assert_not_called(); return rc
        result = self.queue(launch)
        self.assertIn('queued input changed', result['child']['error'])


if __name__ == '__main__': unittest.main(verbosity=2)
