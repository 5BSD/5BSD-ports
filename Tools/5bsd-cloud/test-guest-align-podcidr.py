#!/usr/bin/env python3.12
"""Exercise guest alignment and rollback with a simulated guest, not a VM."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('aligner', Path(__file__).with_name('guest-align-podcidr.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
ARGS = ('10.246.0.0/16', '10.246.4.0/24', '10.246.0.0/24', '172.30.55.0/24', '172.30.55.1')

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = root / 'config'
        self.rc = root / 'rc.conf'
        self.leases = root / 'leases'
        self.leases.mkdir()
        self.state = root / 'state'
        self.config.write_text(json.dumps({'name':'matching-lab','plugins':[{'type':'bridge','bridge':'cni-match','ipam':{'type':'host-local','ranges':[[{'subnet':'10.246.3.0/24','gateway':'10.246.3.1'}]]}}]}))
        self.rc.write_text('hostname="worker"\n')
        (root / 'tests').mkdir()
        (root / 'tests/5bsd-cloud-disposable').touch()
        self.original = self.config.read_bytes(), self.rc.read_bytes()
        self.calls = []
        self.fail = None
        self.extra_fail = None
        self.pods = ''
        self.jails = 'jid'
        self.route = 'interface: vtnet1\n gateway: link#2'
        self.interface = 'vtnet1: flags=1\n inet 172.30.55.2 netmask 0xffffff00'
        self.bridge = 'cni-match: flags=1\n inet 10.246.3.1 netmask 0xffffff00'
        self.bad_post_bridge = False
        self.bad_post_route = False
        self.route_added = False
        self.peer_network = None
        self.patches = [mock.patch.object(m, 'ROOT', root), mock.patch.object(m, 'CONFIG', self.config), mock.patch.object(m, 'RC', self.rc), mock.patch.object(m, 'LEASES', self.leases), mock.patch.object(m, 'STATE', self.state), mock.patch.object(m.os, 'geteuid', return_value=0), mock.patch.object(m.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)), mock.patch.object(m, 'run', side_effect=self.command)]
        for patch in self.patches: patch.start()
        self.addCleanup(self.cleanup)
    def cleanup(self):
        for patch in reversed(self.patches): patch.stop()
        self.tmp.cleanup()
    def command(self, *args):
        self.calls.append(args)
        if self.fail and self.fail(args):
            self.fail = None
            raise subprocess.CalledProcessError(1, args)
        if self.extra_fail and self.extra_fail(args): raise OSError('rollback failure')
        if args[:2] == ('sysctl', '-n'): return '1'
        if args[0] == 'crictl': return self.pods if 'pods' in args else ''
        if args[0] == 'jls': return self.jails
        if args == ('ifconfig','-a'): return self.bridge + '\n' + self.interface
        if args == ('ifconfig','cni-match'):
            if self.route_added and self.bad_post_bridge:
                return 'cni-match: flags=1\n inet 10.246.3.1 netmask 0xffffff00'
            return self.bridge
        if args[:3] == ('ifconfig','cni-match','inet'):
            if args[-1] == '-alias': self.bridge = 'cni-match: flags=1'
            else: self.bridge = 'cni-match: flags=1\n inet ' + args[3].split('/')[0] + ' netmask 0xffffff00'
            return ''
        if args[:2] == ('route','add'): self.route_added = True; self.peer_network = args[3].split('/')[0]; return ''
        if args[:2] == ('route','delete'): self.route_added = False; return ''
        if args == ('ifconfig','vtnet1'): return self.interface
        if args[:3] == ('route','-n','get'):
            if args[3] == '172.30.55.1': return self.route
            if self.bad_post_route: return 'destination: 0.0.0.0\nmask: 0.0.0.0\ngateway: 172.30.55.1\ninterface: vtnet1'
            return 'destination: ' + self.peer_network + '\nmask: 255.255.255.0\ngateway: 172.30.55.1\ninterface: vtnet1'
        if args[0] == 'sysrc': self.rc.write_text('changed by sysrc\n')
        return ''
    def test_success(self):
        result = m.align(*ARGS)
        self.assertEqual(result['result'], 'ALIGNED_NOT_TRAFFIC_TESTED')
        self.assertEqual(json.loads(self.config.read_text())['plugins'][0]['ipam']['ranges'][0][0]['subnet'], '10.246.4.0/24')
        self.assertIn(('route','add','-net','10.246.0.0/24','172.30.55.1'), self.calls)
    def test_old_subnet_can_be_outside_new_cluster(self):
        args = ('10.244.0.0/16', '10.244.1.0/24', '10.244.0.0/24', '172.30.55.0/24', '172.30.55.1')
        self.assertEqual(m.align(*args)['result'], 'ALIGNED_NOT_TRAFFIC_TESTED')
    def test_absent_bridge_and_lease_directory(self):
        self.bridge = ''
        self.leases.rmdir()
        args = ('10.244.0.0/16', '10.244.1.0/24', '10.244.0.0/24', '172.30.55.0/24', '172.30.55.1')
        result = m.align(*args)
        self.assertTrue(result['bridge'].startswith('ABSENT'))
        self.assertEqual(json.loads(self.config.read_text())['plugins'][0]['ipam']['ranges'][0][0]['subnet'], '10.244.1.0/24')
        self.assertFalse(any(call[:2] == ('ifconfig', 'cni-match') for call in self.calls))
        self.assertEqual((self.state/'bridge.before').read_text(), 'ABSENT\n')
    def test_absent_bridge_failure_restores_configuration(self):
        self.bridge = ''
        self.fail = lambda args: args[0] == 'sysrc'
        with self.assertRaises(RuntimeError): m.align(*ARGS)
        self.assertEqual((self.config.read_bytes(), self.rc.read_bytes()), self.original)
        self.assertFalse(self.route_added)
        self.assertEqual(json.loads((self.state/'result.json').read_text())['result'], 'FAILED_ROLLED_BACK')
        self.assertFalse(any(call[:2] == ('ifconfig', 'cni-match') for call in self.calls))
    def test_bridge_appearing_during_alignment_fails(self):
        self.bridge = ''
        original = self.command
        def race(*args):
            if args[:2] == ('route', 'add'):
                self.bridge = 'cni-match: flags=1\n inet 10.246.4.1 netmask 0xffffff00'
            return original(*args)
        with mock.patch.object(m, 'run', side_effect=race), self.assertRaises(RuntimeError): m.align(*ARGS)
        self.assertEqual((self.config.read_bytes(), self.rc.read_bytes()), self.original)
        self.assertFalse(self.route_added)
    def test_bad_input(self):
        for args in [(*ARGS[:1], '10.247.4.0/24', *ARGS[2:]), (*ARGS[:2], '10.246.4.0/24', *ARGS[3:]), (*ARGS[:3], '10.246.0.0/16', ARGS[4]), (*ARGS[:4], '172.30.56.1'), (*ARGS[:1], '10.246.4.1/24', *ARGS[2:])]:
            with self.subTest(args=args), self.assertRaises(ValueError): m.validate(*args)
    def test_kubelet_process_and_query_failure_block(self):
        for code in (0, 2, 127):
            with self.subTest(code=code), mock.patch.object(m.subprocess, 'run', side_effect=[subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], code)]):
                with self.assertRaises(RuntimeError): m.align(*ARGS)
                self.assertFalse(self.state.exists())
    def test_guards(self):
        for attr, value in [('pods','existing'), ('jails','jid\n5'), ('bridge','cni-match: flags=1\n inet 10.246.3.1 netmask 0xffffff00\n member: epair0'), ('bridge','cni-match: flags=1\n inet 10.246.3.1 netmask 0xffff0000'), ('route','interface: vtnet1\n gateway: 172.30.55.254'), ('interface','vtnet1: flags=1\n inet 172.30.56.2 netmask 0xffffff00'), ('interface','vtnet1: flags=1\n inet 10.246.4.2 netmask 0xffffff00')]:
            with self.subTest(attr=attr):
                old = getattr(self, attr); setattr(self, attr, value)
                with self.assertRaises(RuntimeError): m.align(*ARGS)
                self.assertFalse(self.state.exists()); setattr(self, attr, old)
        (self.leases / '10.246.3.2').touch()
        with self.assertRaises(RuntimeError): m.align(*ARGS)
        self.assertFalse(self.state.exists())
    def test_rollback_each_mutation(self):
        for prefix in [('ifconfig','cni-match','inet','10.246.4.1/24'), ('route','add'), ('sysrc',), ('route','-n','get','10.246.0.1')]:
            with self.subTest(prefix=prefix):
                self.fail = lambda args, prefix=prefix: args[:len(prefix)] == prefix
                with self.assertRaises(RuntimeError): m.align(*ARGS)
                report = json.loads((self.state/'result.json').read_text())
                self.assertEqual(report['result'], 'FAILED_ROLLED_BACK')
                self.assertEqual((self.config.read_bytes(), self.rc.read_bytes()), self.original)
                for path in self.state.iterdir(): path.unlink()
                self.state.rmdir()
    def test_wrong_postconditions_roll_back(self):
        for attr in ('bad_post_bridge', 'bad_post_route'):
            with self.subTest(attr=attr):
                setattr(self, attr, True)
                with self.assertRaises(RuntimeError): m.align(*ARGS)
                self.assertEqual(json.loads((self.state/'result.json').read_text())['result'], 'FAILED_ROLLED_BACK')
                self.assertEqual((self.config.read_bytes(), self.rc.read_bytes()), self.original)
                self.assertEqual(self.bridge, 'cni-match: flags=1\n inet 10.246.3.1 netmask 0xffffff00')
                self.assertFalse(self.route_added)
                setattr(self, attr, False)
                for path in self.state.iterdir(): path.unlink()
                self.state.rmdir()

    def test_failed_rollback_reported(self):
        self.fail = lambda args: args[0] == 'sysrc'
        self.extra_fail = lambda args: args[:2] == ('route','delete')
        with self.assertRaises(RuntimeError): m.align(*ARGS)
        report = json.loads((self.state/'result.json').read_text())
        self.assertEqual(report['result'], 'FAILED_ROLLBACK_INCOMPLETE')
        self.assertTrue(report['rollback_errors'])

if __name__ == '__main__': unittest.main()
