import types
import unittest
from unittest.mock import patch

from serial.tools import list_ports_freebsd


class FreeBSDPorts(unittest.TestCase):
    def test_multiport_and_metadata(self):
        devices = ['/dev/cuaU0.0', '/dev/cuaU0.1', '/dev/cuaU0.0.init',
                   '/dev/cuaU0.1.lock', '/dev/cuau1']
        info = (b'ucom0 vendor=0x303a product=0x1001 sernum="abc 123" '
                b'ugen=ugen0.3 ttyname=U0 ttyports=2\n'
                b'legacy ttyname=u1\n')
        with patch.object(list_ports_freebsd.glob, 'glob', return_value=devices), \
             patch.object(list_ports_freebsd.subprocess, 'run',
                          return_value=types.SimpleNamespace(stdout=info)):
            ports = list(list_ports_freebsd.comports())
        self.assertEqual([p.device for p in ports],
                         ['/dev/cuaU0.0', '/dev/cuaU0.1', '/dev/cuau1'])
        for p in ports[:2]:
            self.assertEqual((p.vid, p.pid, p.serial_number, p.location),
                             (0x303a, 0x1001, 'abc 123', 'ugen0.3'))
            self.assertIsNone(p.manufacturer)
            self.assertEqual(p.name, p.device.rsplit('/', 1)[-1])
        self.assertIsNone(ports[2].vid)
        self.assertIsNone(ports[2].pid)
        self.assertIsNone(ports[2].serial_number)
        self.assertEqual(ports[2].name, 'cuau1')

    def test_malformed_quoted_metadata_keeps_device(self):
        # USB strings are device supplied; malformed quoting must not make
        # the entire discovery operation fail.
        info = b'ucom0 vendor=0x303a product=0x1001 sernum="broken ttyname=U2 ttyports=1\n'
        with patch.object(list_ports_freebsd.glob, 'glob', return_value=['/dev/cuaU2.0']), \
             patch.object(list_ports_freebsd.subprocess, 'run',
                          return_value=types.SimpleNamespace(stdout=info)):
            ports = list(list_ports_freebsd.comports())
        self.assertEqual([p.device for p in ports], ['/dev/cuaU2.0'])
        self.assertEqual((ports[0].vid, ports[0].pid), (0x303a, 0x1001))

    def test_unusable_metadata_does_not_hide_ports(self):
        devices = ['/dev/cuaU0.0', '/dev/cuaU1.0']
        info = (b'ugen0 sernum="prefix ttyname=not-a-field" vendor=0x303a\n'
                b'ucom0 vendor=invalid product=0x1001 ttyname=U0\n'
                b'ucom1 vendor=0x303a product=0x1002 ttyname=U1\n')
        with patch.object(list_ports_freebsd.glob, 'glob', return_value=devices), \
             patch.object(list_ports_freebsd.subprocess, 'run',
                          return_value=types.SimpleNamespace(stdout=info)):
            ports = {p.device: p for p in list_ports_freebsd.comports()}
        self.assertEqual(set(ports), set(devices))
        self.assertIsNone(ports['/dev/cuaU0.0'].vid)
        self.assertEqual((ports['/dev/cuaU1.0'].vid, ports['/dev/cuaU1.0'].pid),
                         (0x303a, 0x1002))

    def test_missing_devinfo(self):
        with patch.object(list_ports_freebsd.glob, 'glob', return_value=['/dev/cuaU2.0']), \
             patch.object(list_ports_freebsd.subprocess, 'run', side_effect=OSError('unavailable')):
            ports = list(list_ports_freebsd.comports())
        self.assertEqual([p.device for p in ports], ['/dev/cuaU2.0'])
        self.assertIsNone(ports[0].vid)

    def test_fallback_and_links(self):
        devices = ['/dev/cuaU1.0', '/dev/cuaU1.0.lock']
        with patch.object(list_ports_freebsd.glob, 'glob', return_value=devices), \
             patch.object(list_ports_freebsd.subprocess, 'run',
                          return_value=types.SimpleNamespace(stdout=b'')), \
             patch.object(list_ports_freebsd.list_ports_common, 'list_links',
                          return_value=['/dev/my-serial']):
            ports = list(list_ports_freebsd.comports(include_links=True))
        self.assertEqual([p.device for p in ports], ['/dev/cuaU1.0', '/dev/my-serial'])
        self.assertIsNone(ports[0].vid)
        self.assertEqual(ports[0].name, 'cuaU1.0')


if __name__ == '__main__':
    unittest.main()
