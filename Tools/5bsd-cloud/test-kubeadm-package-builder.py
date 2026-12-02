#!/usr/bin/env python3.12
"""Offline safety tests for the maintained kubeadm package builder."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('build_kubeadm_package', HERE / 'build-kubeadm-package.py')
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)


class KubeadmBuilderTests(unittest.TestCase):
    def test_accepts_json_package_pass_and_records_skips(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as tmp:
            log = Path(tmp) / 'test.log'
            log.write_text('\n'.join(json.dumps(row) for row in (
                {'Action': 'pass', 'Package': 'k8s.io/kubernetes/cmd/kubeadm'},
                {'Action': 'skip', 'Package': 'k8s.io/kubernetes/cmd/kubeadm', 'Test': 'platform'},
            )))
            result = BUILDER.inspect_go_test_log(log)
            self.assertEqual(result['passed_packages'], ['k8s.io/kubernetes/cmd/kubeadm'])
            self.assertEqual(result['skipped'][0]['test'], 'platform')

    def test_rejects_go_test_failure_and_empty_log(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as tmp:
            log = Path(tmp) / 'test.log'
            log.write_text(json.dumps({'Action': 'fail', 'Package': 'p', 'Test': 'bad'}) + '\n')
            with self.assertRaisesRegex(ValueError, 'failed'):
                BUILDER.inspect_go_test_log(log)
            log.write_text('make: nothing executed\n')
            with self.assertRaisesRegex(ValueError, 'no package passes'):
                BUILDER.inspect_go_test_log(log)

    def test_finds_only_one_real_package(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as tmp:
            root = Path(tmp)
            port = root / 'ports/sysutils/kubeadm'
            pkgdir = root / 'workdirs' / str(port).lstrip('/') / 'work/pkg'
            pkgdir.mkdir(parents=True)
            package = pkgdir / 'kubeadm.pkg'
            package.write_bytes(b'pkg')
            self.assertEqual(BUILDER.package_archive(root, port), package)
            (pkgdir / 'extra.pkg').write_bytes(b'extra')
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                BUILDER.package_archive(root, port)


if __name__ == '__main__':
    unittest.main()
