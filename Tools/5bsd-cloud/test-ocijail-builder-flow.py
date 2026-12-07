import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-ocijail-package.py'))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

class Flow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.port = self.root / 'sysutils/ocijail'
        self.port.mkdir(parents=True)
        self.tools = self.root / 'Tools/5bsd-cloud'
        self.tools.mkdir(parents=True)
        for name in b.USER_GATE_FILES:
            (self.tools / name).write_text(name)
        self.script = self.tools / 'build-ocijail-package.py'
        self.script.write_text('retained builder')
        self.ports = self.root / 'ports'
        self.ports.mkdir()
        self.work = self.root / 'work'
        self.source = self.work / 'workdirs' / str(self.port).lstrip('/') / 'work/ocijail-src'
        self.payload = b'packaged executable'
        self.mutate = None
        self.inputs = {'port': 'pinned'}

    def check_output(self, cmd, **kwargs):
        if cmd[0] == '/sbin/sysctl':
            return '2\n'
        if cmd[0] == '/usr/bin/tar':
            return self.payload
        if '-V' in cmd:
            return str(self.source) + '\n'
        self.fail('unexpected check_output: ' + repr(cmd))

    def run_fake(self, cmd, **kwargs):
        log = kwargs['stdout']
        name = Path(log.name).name
        if name == 'patch.log':
            (self.source / 'ocijail').mkdir(parents=True)
            (self.source / 'ocijail/process.cpp').write_text('process')
            (self.source / 'ocijail/example.h').write_text('header')
            for suffix in ('headers/include', 'headers/CLI11-2.3.2/include'):
                d = self.source.parent / suffix
                d.mkdir(parents=True)
                (d / 'header.hpp').write_text('dependency')
        if name == 'test-ocijail-user.log':
            log.write(b'PASS: omitted and valid users accepted; explicit null rejected\n')
        if name == 'test-ocijail-id-validation.log':
            log.write(b'PASS: OCI uid and gid integer boundaries and invalid inputs\n')
        if name == 'resource-test.log':
            log.write(b'PASS 63 resource validation cases (no jail syscalls)\n')
        if name == 'stage.log':
            stage = self.source.parent / 'stage/usr/local/bin/ocijail'
            stage.parent.mkdir(parents=True)
            stage.write_bytes(self.payload)
        if name == 'package.log':
            pkg = self.source.parent / 'pkg'
            pkg.mkdir()
            (pkg / 'ocijail.pkg').write_bytes(b'archive')
            if self.mutate:
                self.mutate()
        return None

    def invoke(self):
        with patch.object(b, '__file__', str(self.script)), patch.object(Path, 'is_relative_to', return_value=True), patch.object(b, 'port_inputs', side_effect=lambda port: dict(self.inputs)), patch.object(b.subprocess, 'check_output', side_effect=self.check_output), patch.object(b.subprocess, 'run', side_effect=self.run_fake), patch.object(b.os, 'umask'):
            return b.main(['--ports', str(self.ports), '--work', str(self.work)])

    def test_success_records_all_gates_and_matches_payload(self):
        self.invoke()
        result = json.loads((self.work / 'result.json').read_text())
        self.assertEqual(result['result'], 'PASS')
        self.assertTrue(result['package_payload_matches_stage'])
        for name in ('test-ocijail-user', 'test-ocijail-id-validation', 'stage', 'upstream-create-test', 'check-plist', 'package'):
            self.assertEqual(result[name], 'PASS')

    def test_header_drift_at_package_is_recorded_as_failure(self):
        self.mutate = lambda: (self.source / 'ocijail/example.h').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'header inputs changed'):
            self.invoke()
        result = json.loads((self.work / 'result.json').read_text())
        self.assertEqual(result['result'], 'FAIL')
        self.assertIn('header inputs changed', result['error'])

    def test_package_binary_mismatch_is_recorded_as_failure(self):
        self.mutate = lambda: (self.source.parent / 'stage/usr/local/bin/ocijail').write_bytes(b'changed')
        with self.assertRaisesRegex(RuntimeError, 'package payload differs'):
            self.invoke()
        self.assertEqual(json.loads((self.work / 'result.json').read_text())['result'], 'FAIL')

    def test_port_input_drift_during_final_package_is_failure(self):
        self.mutate = lambda: self.inputs.update(port='changed')
        with self.assertRaisesRegex(RuntimeError, 'port inputs changed'):
            self.invoke()
        self.assertEqual(json.loads((self.work / 'result.json').read_text())['result'], 'FAIL')

if __name__ == '__main__':
    unittest.main()
