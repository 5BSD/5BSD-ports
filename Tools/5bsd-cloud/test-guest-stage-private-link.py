#!/usr/bin/env python3.12
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('link', Path(__file__).with_name('guest-stage-private-link.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ARGS = ('172.30.58.2/24', '172.30.58.1', ['10.244.0.0/16', '10.96.0.0/12', '10.0.2.0/24'], 'worker')

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); root = Path(self.tmp.name)
        (root/'tests').mkdir(); (root/'tests/5bsd-cloud-disposable').touch()
        self.rc = root/'rc.conf'; self.rc.write_text('hostname="worker"\nifconfig_vtnet1="up"\nifconfig_vtnet1_alias0="inet 172.30.55.2/24"\n')
        self.before = self.rc.read_bytes(); self.state = root/'state'
        self.addresses = 'vtnet0: flags=1\n inet 10.0.2.15 netmask 0xffffff00\nvtnet1: flags=1\n inet 172.30.55.2 netmask 0xffffff00'
        self.pods = ''; self.calls = []
        self.patches = [mock.patch.object(m,'ROOT',root),mock.patch.object(m,'RC',self.rc),mock.patch.object(m,'STATE',self.state),mock.patch.object(m.os,'geteuid',return_value=0),mock.patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess([],1)),mock.patch.object(m,'command',side_effect=self.command)]
        for p in self.patches: p.start()
        self.addCleanup(self.cleanup)
    def cleanup(self):
        for p in reversed(self.patches): p.stop()
        self.tmp.cleanup()
    def command(self,*args):
        self.calls.append(args)
        if args == ('hostname',): return 'worker'
        if args[0]=='sysctl': return '1'
        if args[0]=='crictl': return self.pods
        if args[0]=='jls': return 'jid'
        if args==('ifconfig','-a'): return self.addresses
        if args[:3]==('route','-n','get'): return 'destination: 0.0.0.0\nmask: 0.0.0.0\ninterface: vtnet0'
        raise AssertionError(args)
    def test_stage_only(self):
        r=m.stage(*ARGS)
        self.assertEqual(r['result'],'STAGED_RESTART_REQUIRED')
        self.assertIn('inet 172.30.58.2/24',self.rc.read_text())
        self.assertEqual((self.state/'rc.conf.before').read_bytes(),self.before)
        self.assertFalse(any(c[0] == 'sysrc' or c[:2] in (('route','add'), ('route','delete'), ('ifconfig','vtnet1')) for c in self.calls))
    def test_persistent_mac_preserved(self):
        self.rc.write_text(self.rc.read_text().replace('ifconfig_vtnet1="up"', 'ifconfig_vtnet1="ether 52:54:00:55:01:02"'))
        result=m.stage(*ARGS)
        self.assertEqual(result['result'],'STAGED_RESTART_REQUIRED')
        self.assertIn('ifconfig_vtnet1="ether 52:54:00:55:01:02"', self.rc.read_text())
        self.assertIn('inet 172.30.58.2/24', self.rc.read_text())
    def test_invalid_networks(self):
        for a in [('8.8.8.2/24','8.8.8.1',ARGS[2]),('172.30.55.3/24','172.30.55.1',ARGS[2]),('172.30.58.0/24','172.30.58.1',ARGS[2]),('172.30.58.2/24','172.30.58.2',ARGS[2]),('10.244.1.2/24','10.244.1.1',ARGS[2]),('172.30.58.2/24','172.30.58.1',[])]:
            with self.subTest(a=a), self.assertRaises(ValueError): m.validate(*a)
    def test_conflicts_fail_without_state(self):
        for addresses in [self.addresses.replace('172.30.55.2','172.30.55.3'),self.addresses+'\nvtnet2: flags=1\n inet 172.30.58.5 netmask 0xffffff00']:
            self.addresses=addresses
            with self.assertRaises(RuntimeError): m.stage(*ARGS)
            self.assertFalse(self.state.exists()); self.assertEqual(self.rc.read_bytes(),self.before)
    def test_existing_route_rejected(self):
        original = self.command
        def cmd(*args):
            if args[:3] == ('route','-n','get'): return 'destination: 172.30.58.0\nmask: 255.255.255.0'
            return original(*args)
        with mock.patch.object(m,'command',side_effect=cmd), self.assertRaises(RuntimeError): m.stage(*ARGS)
        self.assertFalse(self.state.exists())
    def test_running_or_unhealthy_kubelet(self):
        for code in (0,2,127):
            with self.subTest(code=code), mock.patch.object(m.subprocess,'run',return_value=subprocess.CompletedProcess([],code)), self.assertRaises(RuntimeError): m.stage(*ARGS)
        self.assertFalse(self.state.exists())
    def test_extra_configuration_rejected(self):
        self.rc.write_bytes(self.before+b'route_foo="172.30.55.2"\n')
        with self.assertRaises(RuntimeError): m.stage(*ARGS)
        self.assertFalse(self.state.exists())
    def test_joined_worker_rejected(self):
        root = Path(self.tmp.name)
        for relative in ('etc/kubernetes/kubelet.conf', 'usr/local/etc/kubernetes/kubelet.conf', 'var/db/kubelet/kubeconfig'):
            with self.subTest(path=relative):
                candidate = root/relative; candidate.parent.mkdir(parents=True, exist_ok=True); candidate.touch()
                with self.assertRaises(RuntimeError): m.stage(*ARGS)
                self.assertFalse(self.state.exists()); candidate.unlink()
    def test_rc_fragments_guard(self):
        root = Path(self.tmp.name)
        fragments = root/'etc/rc.conf.d'; fragments.mkdir(parents=True)
        (fragments/'network').write_text('override')
        with self.assertRaises(RuntimeError): m.stage(*ARGS)
        self.assertFalse(self.state.exists())
        (fragments/'network').unlink()
        self.assertEqual(m.stage(*ARGS)['result'], 'STAGED_RESTART_REQUIRED')
    def test_failure_rolls_back(self):
        real=m.atomic
        def fail(path,data,mode):
            if path==self.rc and data!=self.before: real(path,data,mode); raise OSError('injected')
            return real(path,data,mode)
        with mock.patch.object(m,'atomic',side_effect=fail), self.assertRaises(RuntimeError): m.stage(*ARGS)
        self.assertEqual(self.rc.read_bytes(),self.before)
        self.assertEqual(json.loads((self.state/'result.json').read_text())['result'],'FAILED_ROLLED_BACK')
    def test_rollback_failure_reported(self):
        real=m.atomic
        def fail(path,data,mode):
            if path==self.rc: raise OSError('injected')
            return real(path,data,mode)
        with mock.patch.object(m,'atomic',side_effect=fail), self.assertRaises(RuntimeError): m.stage(*ARGS)
        self.assertEqual(json.loads((self.state/'result.json').read_text())['result'],'FAILED_ROLLBACK_INCOMPLETE')

if __name__=='__main__': unittest.main()
