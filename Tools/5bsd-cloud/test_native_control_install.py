import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import native_control_install as installer


class InstallTests(unittest.TestCase):
    def test_base_then_control_then_check_and_registration(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'root'; root.mkdir()
            pkg = Path(d) / 'pkg-static'; pkg.write_text('fixture')
            calls = []
            def run(command, **kwargs):
                calls.append(command)
                output = '\n'.join(sorted(installer.REQUIRED | {'5BSD-set-base'}))
                return SimpleNamespace(stdout=output)
            with patch.object(installer, '_is_disposable_package_root', return_value=True), \
                    patch.object(installer, 'write_isolated_repo_config', return_value=root / 'repo'), \
                    patch.object(installer, 'clear_package_conflicts'):
                result = installer.install_control_packages(pkg, root, '/verified/repo', ['/verified/pkg'], runner=run)
            self.assertEqual([next(x for x in cmd if x in ('update', 'install', 'add', 'check', 'query'))
                              for cmd in calls], ['update', 'install', 'add', 'check', 'query'])
            self.assertIn('--no-scripts', calls[1]); self.assertIn('--no-scripts', calls[2])
            self.assertEqual(set(result['registered_packages']), installer.REQUIRED | {'5BSD-set-base'})

    def test_reject_unsafe_root_missing_packages_and_failures(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'root'; root.mkdir()
            pkg = Path(d) / 'pkg'; pkg.write_text('fixture')
            with patch.object(installer, '_is_disposable_package_root', return_value=False):
                with self.assertRaises(ValueError): installer.install_control_packages(pkg, root, '/r', ['/p'])
            with patch.object(installer, '_is_disposable_package_root', return_value=True), \
                    patch.object(installer, 'write_isolated_repo_config', return_value=root / 'repo'), \
                    patch.object(installer, 'clear_package_conflicts'):
                with self.assertRaises(ValueError): installer.install_control_packages(pkg, root, '/r', [])
                with self.assertRaises(ValueError):
                    installer.install_control_packages(pkg, root, '/r', ['/p'],
                        runner=lambda *a, **kw: SimpleNamespace(stdout='5BSD-set-base\n'))
                with self.assertRaises(subprocess.CalledProcessError):
                    installer.install_control_packages(pkg, root, '/r', ['/p'],
                        runner=lambda *a, **kw: (_ for _ in ()).throw(subprocess.CalledProcessError(1, a[0])))


if __name__ == '__main__':
    unittest.main()
