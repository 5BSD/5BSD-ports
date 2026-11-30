#!/usr/bin/env python3.12
"""Exercise configuration preview and rejection before any guest mutations."""
import subprocess
import tomllib
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name('guest-matching-runtime-start.sh')
DEFAULT = 'quay.io/dougrabson/pause@sha256:cc02d4cafcd813d02fb4137d83a9fbde86830d684329be422e3ce1df2ab1d583'


class RuntimeConfig(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(['sh', str(SCRIPT), *args], capture_output=True,
                              text=True, timeout=10)

    def test_default_and_explicit_image(self):
        default = self.run_script('--print-config')
        self.assertEqual(default.returncode, 0, default.stderr)
        original = tomllib.loads(default.stdout)
        self.assertEqual(original['crio']['image']['pause_image'], DEFAULT)
        image = '127.0.0.1:5000/5bsd/pause@sha256:' + 'a' * 64
        selected = self.run_script('--pause-image', image, '--print-config')
        self.assertEqual(selected.returncode, 0, selected.stderr)
        expected = tomllib.loads(default.stdout)
        expected['crio']['image']['pause_image'] = image
        self.assertEqual(tomllib.loads(selected.stdout), expected)

    def test_reject_invalid_references(self):
        for image in ('example/pause:latest', 'example/pause@sha256:' + 'a' * 63,
                      DEFAULT + '\n[crio.runtime]\ndefault_runtime="other"',
                      DEFAULT + '"', DEFAULT + '\\', DEFAULT + ' ',
                      '$(id)/pause@sha256:' + 'a' * 64, ''):
            with self.subTest(image=image):
                result = self.run_script('--pause-image', image, '--print-config')
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, '')

    def test_reject_incomplete_or_unknown_arguments(self):
        for args in (('--pause-image',), ('--unknown', '--print-config')):
            result = self.run_script(*args)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
