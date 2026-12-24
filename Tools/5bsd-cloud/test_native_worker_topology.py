import unittest
from worker_boot_config import prejoin_rc_conf


class WorkerTopologyTests(unittest.TestCase):
    def test_linux_and_native_control_plane_worker_addresses(self):
        for address in ('172.30.55.2', '172.30.55.254', '172.30.56.2', '172.30.56.3', '172.30.56.254'):
            with self.subTest(address=address):
                config = prejoin_rc_conf('5bsd-worker-r1', address)
                self.assertIn('ifconfig_vtnet1_alias0="inet ' + address + '/24"', config)
                self.assertIn('kubelet_enable="NO"', config)

    def test_reserved_and_outside_addresses_refused(self):
        for address in ('172.30.55.0', '172.30.55.1', '172.30.55.255',
                        '172.30.56.0', '172.30.56.1', '172.30.56.255',
                        '172.30.57.3', 'not-ip', '::1'):
            with self.subTest(address=address), self.assertRaises(ValueError):
                prejoin_rc_conf('5bsd-worker-r1', address)


if __name__ == '__main__':
    unittest.main()
