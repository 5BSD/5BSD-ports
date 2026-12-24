#!/usr/bin/env python3.12
"""Offline proxy orchestration checks. No SSH or guest processes are executed."""
import argparse
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('proxy', Path(__file__).with_name('configure-matching-proxy.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
p = argparse.ArgumentParser()
p.add_argument('--work', type=Path, required=True)
a, rest = p.parse_known_args()
ROOT = a.work.resolve()
if ROOT.exists() or not ROOT.is_relative_to('/usr/obj'):
    p.error('new work under /usr/obj required')
ROOT.mkdir(mode=0o700)


class ProxyTests(unittest.TestCase):
    def invoke(self, *, ready=True, osname='freebsd', address='172.30.57.3', fail_guard=False):
        work = ROOT/self._testMethodName
        calls = []
        node = {'metadata': {'uid': 'fixture-uid'}, 'status': {
            'nodeInfo': {'operatingSystem': osname},
            'addresses': [{'type': 'InternalIP', 'address': address}],
            'conditions': [{'type': 'Ready', 'status': 'True' if ready else 'False'}]}}
        def fake(cmd, **kwargs):
            calls.append((cmd, kwargs.get('input')))
            remote = cmd[-1]
            if kwargs.get('input') is not None:
                if fail_guard:
                    return subprocess.CompletedProcess(cmd, 1, 'SECRET', 'SECRET')
                return subprocess.CompletedProcess(cmd, 0, '', '')
            if 'get node' in remote:
                out = json.dumps(node)
            elif 'create token' in remote:
                out = 'SECRET_TOKEN'
            elif 'config view' in remote:
                out = 'CA_DATA'
            else:
                raise AssertionError('unexpected command')
            return subprocess.CompletedProcess(cmd, 0, out, '')
        argv = ['proxy', '--control-plane', str(ROOT/'cp'), '--worker', str(ROOT/'worker'),
                '--key', str(ROOT/'key'), '--work', str(work), '--cp-port', '22245',
                '--worker-port', '22244', '--cp-address', '172.30.57.1',
                '--worker-address', '172.30.57.3', '--cluster-cidr', '10.246.0.0/16',
                '--node', '5bsd-worker', '--proxy-sha256', 'a'*64]
        out = io.StringIO()
        with patch.object(sys, 'argv', argv), patch.object(m.subprocess, 'run', side_effect=fake), contextlib.redirect_stdout(out):
            code = m.main()
        self.assertNotIn('SECRET', out.getvalue())
        for path in work.iterdir():
            self.assertNotIn('SECRET_TOKEN', path.read_text())
        return code, calls, json.loads((work/'result.json').read_text())

    def test_start_preserves_configuration(self):
        code, calls, result = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(result['result'], 'START_REQUESTED_NOT_QUALIFIED')
        script = calls[-1][1]
        self.assertIn('SECRET_TOKEN', script)
        self.assertNotIn('pfctl -f', script)
        self.assertNotIn('install -m', script)
        self.assertIn('cmp /tmp/5bsd-matching-proxy/', script)
        self.assertIn('172.30.57.1:6443', script)
        self.assertIn('10.246.0.0/16', script)
        subprocess.run(['sh', '-n'], input=script, text=True, check=True)
        for cmd, _ in calls:
            self.assertIn('StrictHostKeyChecking=yes', cmd)
            self.assertIn('IdentitiesOnly=yes', cmd)

    def test_guard_failure_before_token(self):
        code, calls, result = self.invoke(fail_guard=True)
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result['result'], 'FAILED_INSPECT_BEFORE_RETRY')

    def test_not_ready(self):
        code, calls, _ = self.invoke(ready=False)
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), 2)

    def test_wrong_node_os(self):
        code, calls, _ = self.invoke(osname='linux')
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), 2)

    def test_wrong_node_address(self):
        code, calls, _ = self.invoke(address='172.30.57.9')
        self.assertEqual(code, 1)
        self.assertEqual(len(calls), 2)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]]+rest)
