import importlib.util
import ipaddress
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('route', Path(__file__).with_name('guest-linux-worker-route.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


class Monitor:
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def bind(self, value): self.bound = value
    def recv(self, n): return b'event'


class TestWait(unittest.TestCase):
    def setUp(self):
        for name, value in [('AF_NETLINK', 16), ('NETLINK_ROUTE', 0)]:
            p = patch.object(m.socket, name, value, create=True); p.start(); self.addCleanup(p.stop)
    def test_observes_route_only_after_event(self):
        monitor = Monitor(); observed = []; snapshots = iter(['[]', json.dumps([{'dst':'10.244.1.0/24','gateway':'172.30.58.2','dev':'cluster0'}])])
        def run(*args):
            if 'show' in args: return next(snapshots)
            return '[{"gateway":"172.30.58.2","dev":"cluster0"}]'
        with patch.object(m.socket, 'socket', return_value=monitor), patch.object(m, 'run', side_effect=run), patch.object(m.select, 'select', return_value=([monitor], [], [])):
            m.wait_for_route(ipaddress.IPv4Network('10.244.1.0/24'), ipaddress.IPv4Address('172.30.58.2'), 'cluster0', lambda: observed.append(monitor.bound))
        self.assertEqual(observed, [(0, 0x40)])

    def test_missing_route_times_out(self):
        monitor = Monitor()
        with patch.object(m.socket, 'socket', return_value=monitor), patch.object(m, 'run', return_value='[]'), patch.object(m.select, 'select', return_value=([], [], [])), patch.object(m.time, 'monotonic', side_effect=[0, 1, 121]):
            with self.assertRaisesRegex(RuntimeError, 'timed out'):
                m.wait_for_route(ipaddress.IPv4Network('10.244.1.0/24'), ipaddress.IPv4Address('172.30.58.2'), 'cluster0', lambda: None)


if __name__ == '__main__': unittest.main()
