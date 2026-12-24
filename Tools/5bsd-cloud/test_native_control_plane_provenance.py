import copy
import unittest
from unittest.mock import patch

from native_control_plane_provenance import verify_native_control_plane_builds


def selection(name, origin):
    return {'name': name, 'origin': origin, 'binding': 'CURRENT_PORT_BUILD_VERIFIED',
            'archive': '/usr/obj/example.pkg', 'sha256': 'a' * 64,
            'build_report': '/usr/obj/result.json'}


class ControlPlaneGateTests(unittest.TestCase):
    def setUp(self):
        self.items = [selection('kubernetes-control-plane', 'sysutils/kubernetes-control-plane'),
                      selection('coreos-etcd36', 'devel/etcd36')]

    @patch('native_control_plane_provenance.verify_port_package_build')
    def test_exact_origins_dispatched_to_existing_strict_verifier(self, verify):
        verify.side_effect = [{'verified': 'cp'}, {'verified': 'etcd'}]
        result = verify_native_control_plane_builds(self.items, '/usr/obj/ports')
        self.assertEqual(result['coreos-etcd36'], {'verified': 'etcd'})
        self.assertEqual([str(c.args[1]) for c in verify.call_args_list],
                         ['/usr/obj/ports/sysutils/kubernetes-control-plane',
                          '/usr/obj/ports/devel/etcd36'])

    @patch('native_control_plane_provenance.verify_port_package_build')
    def test_rejects_incomplete_duplicate_wrong_origin_and_weaker_binding(self, verify):
        wrong = copy.deepcopy(self.items); wrong[0]['origin'] = 'devel/etcd36'
        weak = copy.deepcopy(self.items); weak[1]['binding'] = 'HASH_PINNED_EXISTING_ARCHIVE'
        unknown = copy.deepcopy(self.items); unknown[1]['name'] = 'etcd'
        missing_digest = copy.deepcopy(self.items); del missing_digest[0]['sha256']
        for items in (self.items[:1], self.items + self.items[:1], wrong, weak, unknown, missing_digest):
            with self.subTest(items=items), self.assertRaises(ValueError):
                verify_native_control_plane_builds(items, '/usr/obj/ports')
        verify.assert_not_called()

    @patch('native_control_plane_provenance.verify_port_package_build')
    def test_build_evidence_rejection_propagates(self, verify):
        verify.side_effect = ValueError('stale build inputs')
        with self.assertRaisesRegex(ValueError, 'stale build inputs'):
            verify_native_control_plane_builds(self.items, '/usr/obj/ports')


if __name__ == '__main__':
    unittest.main()
