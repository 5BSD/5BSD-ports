#!/usr/bin/env python3.12
"""Tests for the CRI-O package database tool and the runtime dependency gate."""
import importlib.util
import json
from pathlib import Path
import subprocess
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

    def fixture(self, root, manifest):
        """A reviewed-looking snapshot database, its receipt and a tar 'package' holding +MANIFEST."""
        (root / 'db').mkdir()
        subprocess.run([tool.SQLITE, str(root / 'db/local.sqlite'), 'create table packages(name text);'], check=True)
        receipt = root / 'result.json'
        receipt.write_text(json.dumps({'result': 'PASS', 'database_sha256': tool.sha(root / 'db/local.sqlite')}))
        (root / 'pkgsrc').mkdir()
        (root / 'pkgsrc/+MANIFEST').write_text(json.dumps(manifest))
        package = root / 'conmon.pkg'
        subprocess.run(['tar', '-cf', str(package), '-C', str(root / 'pkgsrc'), '+MANIFEST'], check=True)
        return receipt, package, 'conmon=%s=%s' % (package, tool.sha(package))

    def test_symlink_in_source_database_refused(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as name:
            root = Path(name)
            receipt, package, spec = self.fixture(root, {'name': 'conmon', 'origin': 'sysutils/conmon', 'version': '1'})
            (root / 'db/outside').symlink_to('/etc/passwd')
            with self.assertRaises(SystemExit):
                self.run_tool(root / 'w', root / 'db', receipt, [spec])
            self.assertFalse((root / 'w').exists())

    def test_non_pass_parent_receipt_refused(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as name:
            root = Path(name)
            receipt, package, spec = self.fixture(root, {'name': 'conmon', 'origin': 'sysutils/conmon', 'version': '1'})
            receipt.write_text(json.dumps({'result': 'FAIL', 'database_sha256': tool.sha(root / 'db/local.sqlite')}))
            with self.assertRaises(SystemExit):
                self.run_tool(root / 'w', root / 'db', receipt, [spec])
            self.assertFalse((root / 'w').exists())

    def test_manifest_identity_mismatch_fails_the_receipt(self):
        with tempfile.TemporaryDirectory(dir='/usr/obj') as name:
            root = Path(name)
            for label, manifest in (('name', {'name': 'ocijail', 'origin': 'sysutils/conmon', 'version': '1'}),
                                    ('origin', {'name': 'conmon', 'origin': 'other/conmon', 'version': '1'})):
                with self.subTest(label), tempfile.TemporaryDirectory(dir='/usr/obj') as sub:
                    sub = Path(sub)
                    receipt, package, spec = self.fixture(sub, manifest)
                    with patch('builtins.print'):
                        failed = self.run_tool(sub / 'w', sub / 'db', receipt, [spec])
                    self.assertTrue(failed)
                    result = json.loads((sub / 'w/result.json').read_text())
                    self.assertEqual(result['result'], 'FAIL')
                    self.assertIn('unexpected package identity', result['error'])
                    self.assertNotIn('database_sha256', result)

    def test_success_path_registers_the_manifest_that_was_hashed(self):
        real_run = subprocess.run
        calls = []

        def fake_pkg(command, **kwargs):
            if command[0] != tool.PKG:
                return real_run(command, **kwargs)
            calls.append(command[3])
            out = 'conmon 2.2.1_16\n' if command[3] == 'query' else ''
            return subprocess.CompletedProcess(command, 0, stdout=out, stderr='')

        with tempfile.TemporaryDirectory(dir='/usr/obj') as name:
            root = Path(name)
            manifest = {'name': 'conmon', 'origin': 'sysutils/conmon', 'version': '2.2.1_16'}
            receipt, package, spec = self.fixture(root, manifest)
            with patch.object(tool.subprocess, 'run', side_effect=fake_pkg), patch('builtins.print'):
                failed = self.run_tool(root / 'w', root / 'db', receipt, [spec])
            self.assertFalse(failed)
            result = json.loads((root / 'w/result.json').read_text())
            self.assertEqual(result['result'], 'PASS')
            self.assertEqual(result['database_sha256'], tool.sha(root / 'w/db/local.sqlite'))
            self.assertEqual(result['packages'], [{'name': 'conmon', 'version': '2.2.1_16',
                                                   'package_sha256': tool.sha(package)}])
            self.assertEqual(calls, ['unregister', 'register', 'query', 'check'])
            self.assertEqual(json.loads((root / 'w/conmon.manifest').read_text()), manifest)
            self.assertTrue(any('not a guest-built' in x for x in result['limitations']))
            self.assertEqual(tool.sha(root / 'db/local.sqlite'), result['source_database_sha256'])


if __name__ == '__main__':
    unittest.main()
