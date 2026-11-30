#!/usr/bin/env python3.12
import copy
import unittest
from node_metadata_evidence import validate, validate_transition


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.kernel = {'node_name': 'worker', 'boot_id_hex': '00112233445566778899aabbccddeeff', 'kernel_version': '16.0-CURRENT', 'os_image': '5BSD 16.0-CURRENT'}
        self.node = {'metadata': {'name': 'worker', 'uid': 'node-uid', 'labels': {'kubernetes.io/os': 'freebsd'}}, 'status': {'nodeInfo': {'operatingSystem': 'freebsd', 'bootID': '00112233-4455-6677-8899-aabbccddeeff', 'kernelVersion': '16.0-CURRENT', 'osImage': '5BSD 16.0-CURRENT'}}}

    def test_exact_kernel_metadata(self):
        self.assertEqual(validate(self.node, self.kernel)['node_uid'], 'node-uid')

    def test_original_empty_fields_rejected(self):
        for key in ('bootID', 'kernelVersion', 'osImage'):
            with self.subTest(key=key):
                node = copy.deepcopy(self.node)
                node['status']['nodeInfo'][key] = ''
                with self.assertRaises(ValueError): validate(node, self.kernel)

    def test_incorrect_sources_rejected(self):
        for key, value in [('boot_id_hex', 'f'*32), ('kernel_version', 'wrong'), ('os_image', 'wrong'), ('node_name', 'other')]:
            with self.subTest(key=key):
                with self.assertRaises(ValueError): validate(self.node, dict(self.kernel, **{key: value}))

    def test_malformed_kernel_identifier_rejected(self):
        for raw in ('', '00'*15, '00'*17, 'z'*32, None):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError): validate(self.node, dict(self.kernel, boot_id_hex=raw))

    def test_linux_mislabel_rejected(self):
        node = copy.deepcopy(self.node)
        node['metadata']['labels']['kubernetes.io/os'] = 'linux'
        with self.assertRaises(ValueError): validate(node, self.kernel)

    def test_restart_preserves_boot_id(self):
        validate_transition(self.node, self.kernel, self.node, self.kernel, 'kubelet-restart')
        with self.assertRaises(ValueError): validate_transition(self.node, self.kernel, self.node, self.kernel, 'guest-reboot')

    def test_reboot_changes_boot_id(self):
        node = copy.deepcopy(self.node)
        node['status']['nodeInfo']['bootID'] = 'ffeeddcc-bbaa-9988-7766-554433221100'
        kernel = dict(self.kernel, boot_id_hex='ffeeddccbbaa99887766554433221100')
        validate_transition(self.node, self.kernel, node, kernel, 'guest-reboot')
        with self.assertRaises(ValueError): validate_transition(self.node, self.kernel, node, kernel, 'kubelet-restart')

    def test_node_replacement_is_not_reboot(self):
        node = copy.deepcopy(self.node)
        node['metadata']['uid'] = 'replacement'
        with self.assertRaises(ValueError): validate_transition(self.node, self.kernel, node, self.kernel, 'kubelet-restart')


if __name__ == '__main__':
    unittest.main()
