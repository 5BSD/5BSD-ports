#!/usr/bin/env python3.12
"""Tests for the CRI-O package database tool and the runtime dependency gate."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = load('prepare_crio_package_db', 'prepare-crio-package-db.py')
deps = load('package_runtime_dependencies', 'package_runtime_dependencies.py')

# CRI-O's RUN_DEPENDS as the port declares them.
DECLARED = ('conmon>=2.2.1_11:sysutils/conmon '
            'ocijail>=0.6.1.20261016_4:sysutils/ocijail '
            'containernetworking-plugins>=0.6_21:net/containernetworking-plugins '
            'container-libs-common>=0:sysutils/containers-common')
FULL = {name: {'origin': origin, 'version': version} for name, origin, version in (
    ('conmon', 'sysutils/conmon', '2.2.1_16'),
    ('ocijail', 'sysutils/ocijail', '0.6.1.20261016_26'),
    ('containernetworking-plugins', 'net/containernetworking-plugins', '0.6_73'),
    ('container-libs-common', 'sysutils/containers-common', '0.67.2_1'))}


class RuntimeDependencyGate(unittest.TestCase):
    def test_empty_dependency_list_fails(self):
        # NO_DEPENDS leaves the list empty unless the private database holds
        # the dependencies; the package must then be refused.
        with self.assertRaisesRegex(ValueError, 'omitted RUN_DEPENDS'):
            deps.check_runtime_dependencies(DECLARED, {'deps': {}})
        with self.assertRaisesRegex(ValueError, 'omitted RUN_DEPENDS'):
            deps.check_runtime_dependencies(DECLARED, {})

    def test_each_missing_dependency_fails(self):
        for name in FULL:
            partial = {k: v for k, v in FULL.items() if k != name}
            with self.subTest(missing=name), self.assertRaisesRegex(ValueError, name):
                deps.check_runtime_dependencies(DECLARED, {'deps': partial})

    def test_all_four_pass(self):
        with patch.object(deps.subprocess, 'check_output', return_value='>'):
            checks = deps.check_runtime_dependencies(DECLARED, {'deps': FULL})
        self.assertEqual(len(checks), 4)


class PackageDatabaseTool(unittest.TestCase):
    def test_package_argument_shapes(self):
        digest = '0' * 64
        self.assertEqual(tool.parse_package('conmon=/usr/obj/x.pkg=' + digest),
                         ('conmon', Path('/usr/obj/x.pkg'), digest))
        for bad in ('kubelet=/usr/obj/x.pkg=' + digest, 'conmon=/usr/obj/x.pkg=abc',
                    'conmon', 'conmon=' + digest):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                tool.parse_package(bad)

    def run_tool(self, work, database, receipt, packages):
        argv = ['--database', str(database), '--source-receipt', str(receipt), '--work', str(work)]
        for package in packages:
            argv += ['--package', package]
        return tool.main(argv)

    def test_refusals(self):
        # Paths under /usr/obj are required, so build the fixture there.
        with tempfile.TemporaryDirectory(dir='/usr/obj') as name:
            root = Path(name)
            (root / 'db').mkdir()
            (root / 'db/local.sqlite').write_bytes(b'x')
            receipt = root / 'result.json'
            package = root / 'conmon.pkg'
            package.write_bytes(b'p')
            digest = tool.sha(package)
            spec = 'conmon=%s=%s' % (package, digest)
            receipt.write_text(json.dumps({'result': 'PASS', 'database_sha256': '1' * 64}))
            with self.subTest('receipt for another database'), self.assertRaises(SystemExit):
                self.run_tool(root / 'w1', root / 'db', receipt, [spec])
            receipt.write_text(json.dumps({'result': 'PASS', 'database_sha256': tool.sha(root / 'db/local.sqlite')}))
            with self.subTest('package hash mismatch'), self.assertRaises(SystemExit):
                self.run_tool(root / 'w2', root / 'db', receipt, ['conmon=%s=%s' % (package, '2' * 64)])
            with self.subTest('duplicate package'), self.assertRaises(SystemExit):
                self.run_tool(root / 'w3', root / 'db', receipt, [spec, spec])
            (root / 'w4').mkdir()
            with self.subTest('existing work directory'), self.assertRaises(SystemExit):
                self.run_tool(root / 'w4', root / 'db', receipt, [spec])
            with self.subTest('outside /usr/obj'), self.assertRaises(SystemExit):
                self.run_tool(Path('/tmp/crio-db-refused'), root / 'db', receipt, [spec])
            for refused in ('w1', 'w2', 'w3'):
                self.assertFalse((root / refused).exists())


if __name__ == '__main__':
    unittest.main()
