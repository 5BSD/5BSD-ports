import hashlib
import base64
import importlib.util
import contextlib
import io
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('launcher', Path(__file__).with_name('run-native-control-image.py'))
launcher = importlib.util.module_from_spec(spec); spec.loader.exec_module(launcher)


class LauncherTests(unittest.TestCase):
    def test_receipt_image_and_hostkey_pins(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); image = root / 'guest.img'; image.write_bytes(b'image')
            encoded = base64.b64encode(b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20' + b'x' * 32).decode()
            hosts = root / 'known_hosts'; hosts.write_text('[127.0.0.1]:25441 ssh-ed25519 ' + encoded + '\n')
            report = {'result': 'BUILT_NOT_BOOTED', 'guest_image_sha256': launcher.sha(image),
                      'known_hosts_sha256': launcher.sha(hosts)}
            (root / 'result.json').write_text(json.dumps(report))
            self.assertEqual(launcher.verify_image(root, 25441)['image_sha256'], launcher.sha(image))
            with self.assertRaisesRegex(ValueError, 'port'): launcher.verify_image(root, 25442)
            image.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'digest'): launcher.verify_image(root, 25441)
            image.write_bytes(b'image'); hosts.write_text('wrong')
            with self.assertRaisesRegex(ValueError, 'digest'): launcher.verify_image(root, 25441)
            hosts.write_text('[127.0.0.1]:25441 ssh-ed25519 ZmFrZQ==\n')
            report['known_hosts_sha256'] = launcher.sha(hosts)
            (root / 'result.json').write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, 'structure'): launcher.verify_image(root, 25441)
            hosts.write_text('[127.0.0.1]:25441 ssh-ed25519 ' + encoded + '\n')
            report['known_hosts_sha256'] = launcher.sha(hosts)
            report['result'] = 'FAIL'; (root / 'result.json').write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, 'receipt'): launcher.verify_image(root, 25441)

    def test_private_switch_socket_and_permission_guards(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); root.chmod(0o700)
            with socket.socket(socket.AF_UNIX) as sock:
                sock.bind(str(root / 'ctl')); (root / 'ctl').chmod(0o600)
                launcher.verify_switch(root)
                (root / 'ctl').chmod(0o666)
                with self.assertRaises(ValueError): launcher.verify_switch(root)
            (root / 'ctl').unlink()
            with socket.socket(socket.AF_UNIX) as sock:
                sock.bind(str(root / 'real')); (root / 'real').chmod(0o600)
                (root / 'ctl').symlink_to(root / 'real')
                with self.assertRaises(ValueError): launcher.verify_switch(root)

    def test_shared_switch_two_cpu_and_explicit_unique_nic_identity(self):
        cmd = launcher.build_command('/usr/obj/cp', '/usr/obj/switch', 25441, 17, '/qemu')
        self.assertIn('vde,id=cluster,sock=/usr/obj/switch', cmd)
        self.assertIn('virtio-net-pci,netdev=cluster,mac=52:54:00:55:11:02', cmd)
        other = launcher.build_command('/usr/obj/cp2', '/usr/obj/switch', 25442, 18, '/qemu')
        self.assertIn('virtio-net-pci,netdev=cluster,mac=52:54:00:55:12:02', other)
        self.assertNotEqual(cmd[cmd.index('-device', cmd.index('-netdev', cmd.index('-drive')) + 1) + 1],
                            other[other.index('-device', other.index('-netdev', other.index('-drive')) + 1) + 1])
        self.assertEqual(cmd[cmd.index('-smp') + 1], '2')
        for port, node in ((22, 1), (25441, 0), (25441, 255)):
            with self.assertRaises(ValueError): launcher.build_command('/usr/obj/cp', '/usr/obj/switch', port, node, '/qemu')
        with self.assertRaises(ValueError): launcher.build_command('/usr/obj/cp,bad', '/usr/obj/switch', 25441, 1, '/qemu')

    def test_existing_launch_evidence_refused_before_qemu(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); work = root / 'work'; work.mkdir()
            switch = root / 'switch'; switch.mkdir()
            (work / 'serial.log').write_text('previous run')
            argv = ['launcher', '--work', str(work), '--switch-socket', str(switch),
                    '--ssh-port', '25441', '--node-id', '17']
            original = Path.is_relative_to
            def relative(path, other):
                return original(path, root) if other == '/usr/obj' else original(path, other)
            with patch.object(Path, 'is_relative_to', relative), patch.object(sys, 'argv', argv), \
                    patch.object(launcher.subprocess, 'call') as launch, \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                launcher.main()
            launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
