import importlib.util
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('lab_cni', Path(__file__).with_name('guest-linux-lab-cni.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Setup(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        m.MARKER = root / 'marker'; m.MARKER.touch()
        m.CONFIG_DIR = root / 'config'; m.CONFIG_DIR.mkdir()
        m.PLUGIN_DIR = root / 'bin'; m.PLUGIN_DIR.mkdir()
        m.LEASE_DIR = root / 'leases'
        for name in ('bridge', 'host-local', 'loopback', 'portmap'):
            plugin = m.PLUGIN_DIR / name
            plugin.write_text('fixture'); plugin.chmod(0o755)
        self.crictl = root / 'crictl'; self.crictl.write_text('fixture'); self.crictl.chmod(0o755)
        self.response = {
            'hostname': 'linux-cp',
            'kubectl': json.dumps({'metadata': {'name': 'linux-cp'}, 'spec': {'podCIDR': '10.244.0.0/24'}}),
            str(self.crictl): '{"items": []}', 'sysctl': '1',
            '/usr/bin/containerd': '[plugins."io.containerd.grpc.v1.cri"]\nexample = true\n[plugins."io.containerd.cri.v1.runtime".cni]\nconf_dir = "' + str(m.CONFIG_DIR) + '"\nbin_dirs = ["' + str(m.PLUGIN_DIR) + '"]\n',
            'ip link': '[]', 'ip address': '[]', 'ip route': '[]'}
        self.active = 3
        def fake_run(*args):
            key = args[0]
            if key == 'ip':
                key += ' ' + next(x for x in ('link', 'address', 'route') if x in args)
            return self.response[key]
        self.stack = [patch.object(m.os, 'geteuid', return_value=0),
                      patch.object(m, 'verify_default_containerd'),
                      patch.object(m, 'run', side_effect=fake_run),
                      patch.object(m.subprocess, 'run', side_effect=lambda *a, **k: type('Result', (), {'returncode': self.active})())]
        for item in self.stack:
            item.start(); self.addCleanup(item.stop)

    def invoke(self):
        m.configure('linux-cp', '10.244.0.0/16', '10.244.0.0/24', str(self.crictl))

    def test_valid_configuration_preserves_pod_source(self):
        self.invoke()
        config = json.loads((m.CONFIG_DIR / m.OUTPUT).read_text())
        bridge, portmap = config['plugins']
        self.assertFalse(bridge['ipMasq'])
        self.assertEqual(bridge['ipam']['ranges'][0][0]['subnet'], '10.244.0.0/24')
        self.assertTrue(portmap['capabilities']['portMappings'])
        self.assertEqual(len(list(m.CONFIG_DIR.iterdir())), 1)

    def test_refuses_unsafe_preconditions_without_publication(self):
        for key, value in [('hostname', 'other'), ('kubectl', '{}'),
                           (str(self.crictl), '{"items": [{}]}'), ('sysctl', '0'),
                           ('/usr/bin/containerd', '[plugins]\n'),
                           ('ip link', '[{"ifname":"cni-5bsd"}]'),
                           ('ip address', '[{"addr_info":[{"family":"inet","local":"10.244.0.7","prefixlen":24}]}]'),
                           ('ip route', '[{"dst":"10.244.0.0/16"}]')]:
            with self.subTest(key=key):
                old = self.response[key]; self.response[key] = value
                with self.assertRaises(RuntimeError): self.invoke()
                self.assertEqual(list(m.CONFIG_DIR.iterdir()), [])
                self.response[key] = old
        self.active = 0
        with self.assertRaises(RuntimeError): self.invoke()
        self.assertEqual(list(m.CONFIG_DIR.iterdir()), [])

    def test_conflicts_and_failed_publication(self):
        (m.CONFIG_DIR / 'other.conf').touch()
        with self.assertRaises(RuntimeError): self.invoke()
        (m.CONFIG_DIR / 'other.conf').unlink()
        m.LEASE_DIR.mkdir(); (m.LEASE_DIR / '10.244.0.2').touch()
        with self.assertRaises(RuntimeError): self.invoke()
        (m.LEASE_DIR / '10.244.0.2').unlink()
        with patch.object(m.os, 'link', side_effect=OSError('publication failed')):
            with self.assertRaises(OSError): self.invoke()
        self.assertEqual(list(m.CONFIG_DIR.iterdir()), [])

    def test_rejects_bad_cidr(self):
        for cluster, pod in [('10.244.0.0/16','10.245.0.0/24'), ('10.244.0.0/16','10.244.0.0/25')]:
            with self.assertRaises(ValueError): m.configure('linux-cp', cluster, pod)

    def test_rejects_runtime_probe_without_installed_tool_or_local_socket(self):
        with self.assertRaises(RuntimeError):
            m.configure('linux-cp', '10.244.0.0/16', '10.244.0.0/24', '/missing/crictl')
        with self.assertRaises(ValueError):
            m.configure('linux-cp', '10.244.0.0/16', '10.244.0.0/24', str(self.crictl), 'tcp://127.0.0.1:1234')

    def test_host_sandbox_is_inspected_and_inventory_rechecked(self):
        sid = 'a' * 64
        calls = []
        def cri(*args):
            calls.append(args)
            if 'pods' in args: return json.dumps({'items': [{'id': sid}]})
            return json.dumps({'status': {'id': sid, 'linux': {'namespaces': {'options': {'network': 2}}}}})
        with patch.object(m, 'run', side_effect=cri):
            self.assertEqual(m.host_network_sandboxes(str(self.crictl), 'unix:///run/containerd/containerd.sock'), [sid])
        self.assertEqual(len(calls), 2)

    def test_real_etcd_inspection(self):
        fixture = json.loads(Path(__file__).with_name('real-etcd-inspect.json').read_text())
        sid = fixture['status']['id']
        def cri(*args):
            if 'pods' in args: return json.dumps({'items': [{'id': sid}]})
            self.assertEqual(args[-2:], ('inspectp', sid))
            return json.dumps(fixture)
        with patch.object(m, 'run', side_effect=cri):
            self.assertEqual(m.host_network_sandboxes(str(self.crictl), 'unix:///run/containerd/containerd.sock'), [sid])

    def test_sandbox_inspection_rejects_nonhost_or_missing_mode(self):
        sid = 'a' * 64
        for mode in (0, 1, 3, None, True, 'POD'):
            def cri(*args):
                if 'pods' in args: return json.dumps({'items': [{'id': sid}]})
                return json.dumps({'status': {'id': sid, 'linux': {'namespaces': {'options': {'network': mode}}}}})
            with self.subTest(mode=mode), patch.object(m, 'run', side_effect=cri), self.assertRaises(RuntimeError):
                m.host_network_sandboxes(str(self.crictl), 'unix:///run/containerd/containerd.sock')

    def test_inventory_change_fails_before_publication(self):
        with patch.object(m, 'host_network_sandboxes', side_effect=[['a'*64], ['b'*64]]):
            with self.assertRaisesRegex(RuntimeError, 'inventory changed'): self.invoke()
        self.assertEqual(list(m.CONFIG_DIR.iterdir()), [])

    def test_competing_containerd_cni_paths_refused(self):
        self.response['/usr/bin/containerd'] += '[plugins."io.containerd.grpc.v1.cri".cni]\nconf_dir="/different"\nbin_dir="/opt/cni/bin"\n'
        with self.assertRaisesRegex(RuntimeError, 'CNI paths'): self.invoke()
        self.assertEqual(list(m.CONFIG_DIR.iterdir()), [])


class OutputTests(unittest.TestCase):
    def test_stderr_warning_does_not_corrupt_json(self):
        value = m.run(sys.executable, '-c', 'import sys; print("warning", file=sys.stderr); print("{}")')
        self.assertEqual(json.loads(value), {})


if __name__ == '__main__': unittest.main()
