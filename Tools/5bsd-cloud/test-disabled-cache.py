#!/usr/bin/env python3.12
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).parent

class DisabledCache(unittest.TestCase):
    def test_default_observation(self):
        for script in ('check-upstreams.py', 'check-releases.py'):
            with self.subTest(script=script):
                spec = importlib.util.spec_from_file_location('candidate', HERE / script)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                commit = 'a' * 40
                if script == 'check-upstreams.py':
                    record = {'name': 'fixture', 'url': 'https://github.com/a/b.git', 'ref': 'refs/heads/main', 'commit': commit}
                    response = commit + '\trefs/heads/main\n'
                else:
                    record = {'name': 'fixture', 'url': 'https://github.com/a/b.git', 'baseline': 'v1.0.0'}
                    response = commit + '\trefs/tags/v1.0.0\n'
                with patch.object(module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=response)) as run:
                    self.assertEqual(module.check(record)['status'], 'UNCHANGED')
                    self.assertEqual(run.call_count, 1)

    def test_rejected_before_external_action(self):
        for script in ('check-upstreams.py', 'check-releases.py'):
            with self.subTest(script=script), tempfile.TemporaryDirectory() as tmp:
                cache = Path(tmp) / 'missing'
                spec = importlib.util.spec_from_file_location('candidate', HERE / script)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                with patch.object(module.subprocess, 'run', side_effect=AssertionError('external command called')):
                    with self.assertRaisesRegex(ValueError, 'fetch cache is disabled'):
                        module.check({}, cache)
                result = subprocess.run([sys.executable, str(HERE / script), '--fetch-root', str(cache)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn('fetch cache is disabled', result.stderr)
                self.assertFalse(cache.exists())
                target = Path(tmp) / 'target'
                target.mkdir()
                cache.symlink_to(target, target_is_directory=True)
                result = subprocess.run([sys.executable, str(HERE / script), '--fetch-root', str(cache)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(list(target.iterdir()), [])

if __name__ == '__main__':
    unittest.main()
