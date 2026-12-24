import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('route', Path(__file__).with_name('guest-linux-worker-route.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ARGS = ('worker', '10.246.0.0/16', '10.246.4.0/24', '172.30.55.0/24', '172.30.55.1', '172.30.55.2', 'cluster0')

class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        m.MARKER = root/'marker'; m.MARKER.touch(); m.OVERLAY = root/'overlay'; m.GENERATED = root/'generated'
        m.GENERATED.write_text('[Route]\nDestination=10.246.4.0/24\nGateway=172.30.55.2\n')
        self.calls = []; self.route = False; self.api_ip = '172.30.55.2'; self.fail = None; self.bad_final = False; self.foreign = False
        def run(*args):
            self.calls.append(args)
            if self.fail and self.fail(args): raise RuntimeError('injected failure')
            if args[0] == 'kubectl': return json.dumps({'metadata':{'name':'worker'},'spec':{'podCIDR':'10.246.4.0/24'},'status':{'addresses':[{'type':'InternalIP','address':self.api_ip}]}})
            if args[:5] == ('ip','-j','-4','address','show'): return '[{"addr_info":[{"local":"172.30.55.1","prefixlen":24}]}]'
            if args[:5] == ('ip','-j','-4','route','get'):
                gw = '172.30.55.3' if self.bad_final else '172.30.55.2'
                return json.dumps([{'dev':'cluster0', **({} if args[-1]=='172.30.55.2' else {'gateway':gw})}])
            if args[:5] == ('ip','-j','-4','route','show'):
                return json.dumps([{'dst':'10.246.4.0/24','gateway':'172.30.55.3' if self.foreign else '172.30.55.2','dev':'cluster0'}] if self.route or self.foreign else [])
            if args == ('networkctl','reload'): self.route = m.OVERLAY.exists()
            return ''
        def wait(pod, gateway, interface, reload_action): reload_action()
        for p in (patch.object(m.os,'geteuid',return_value=0),patch.object(m,'run',side_effect=run),patch.object(m,'wait_for_route',side_effect=wait)):
            p.start(); self.addCleanup(p.stop)
    def test_success_and_networkd_owns_route(self):
        m.configure(*ARGS)
        self.assertIn('to: 10.246.4.0/24',m.OVERLAY.read_text())
        self.assertEqual(m.OVERLAY.stat().st_mode & 0o777,0o600)
        self.assertFalse(any(x[:4] == ('ip','-4','route','add') for x in self.calls))
        self.assertEqual(sum(x[0].endswith('systemd-networkd-wait-online') for x in self.calls),2)
    def test_api_mismatch_and_existing_route(self):
        self.api_ip = '172.30.55.3'
        with self.assertRaises(RuntimeError): m.configure(*ARGS)
        self.api_ip = '172.30.55.2'; self.route = True
        with self.assertRaises(RuntimeError): m.configure(*ARGS)
        self.assertFalse(m.OVERLAY.exists())
    def test_generate_mismatch_rolls_back(self):
        m.GENERATED.write_text('[Route]\nDestination=10.246.4.0/24\n[Route]\nGateway=172.30.55.2\n')
        with self.assertRaises(RuntimeError): m.configure(*ARGS)
        self.assertFalse(m.OVERLAY.exists())
    def test_lookup_changed_after_completion_rolls_back(self):
        self.bad_final = True
        with self.assertRaisesRegex(RuntimeError, 'route changed'): m.configure(*ARGS)
        self.assertFalse(m.OVERLAY.exists()); self.assertFalse(self.route)
        self.assertFalse(any(x[:4] == ('ip','-4','route','del') for x in self.calls))
    def test_rollback_does_not_remove_foreign_route(self):
        def fail_wait(pod,gateway,interface,reload_action):
            reload_action(); self.foreign = True; raise RuntimeError('injected failure')
        with patch.object(m,'wait_for_route',side_effect=fail_wait):
            with self.assertRaisesRegex(RuntimeError,'rollback incomplete'): m.configure(*ARGS)
        self.assertFalse(m.OVERLAY.exists())
        self.assertFalse(any(x[:4] == ('ip','-4','route','del') for x in self.calls))
    def test_wait_online_failure_reports_rollback_failure(self):
        self.fail = lambda args: args[0].endswith('systemd-networkd-wait-online')
        with self.assertRaisesRegex(RuntimeError,'rollback incomplete'): m.configure(*ARGS)
    def test_invalid_topology(self):
        with self.assertRaises(ValueError): m.configure('worker','10.246.0.0/16','10.246.4.0/24','10.246.5.0/24','10.246.5.1','10.246.5.2','cluster0')
        self.assertEqual(self.calls,[])

if __name__ == '__main__': unittest.main()
