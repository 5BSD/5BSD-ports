#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import unittest
spec = importlib.util.spec_from_file_location('profile', Path(__file__).with_name('guest-linux-etcd-cpu.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.text = 'apiVersion: v1\nkind: Pod\nmetadata:\n  name: etcd\nspec:\n  containers:\n  - command:\n    - etcd\n    - --data-dir=/var/lib/etcd\n    image: registry.k8s.io/etcd:test\n'+module.OLD+'    livenessProbe:\n      timeoutSeconds: 15\n'

    def test_only_request_changes(self):
        result = module.transform(self.text)
        self.assertEqual(result, self.text.replace('cpu: 100m', 'cpu: 500m'))

    def test_custom_request_rejected(self):
        with self.assertRaises(ValueError):
            module.transform(self.text.replace('cpu: 100m', 'cpu: 200m'))

    def test_already_applied_rejected(self):
        with self.assertRaises(ValueError):
            module.transform(module.transform(self.text))

    def test_other_manifest_rejected(self):
        with self.assertRaises(ValueError):
            module.transform(self.text.replace('  name: etcd', '  name: kube-apiserver'))

    def test_multiple_resource_blocks_rejected(self):
        with self.assertRaises(ValueError):
            module.transform(self.text+module.OLD)


if __name__ == '__main__':
    unittest.main()
