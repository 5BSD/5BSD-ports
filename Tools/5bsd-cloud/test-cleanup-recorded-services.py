#!/usr/bin/env python3.12
import importlib.util
import json
from pathlib import Path
import unittest
spec = importlib.util.spec_from_file_location('cleanup', Path(__file__).with_name('cleanup-recorded-services.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
UID = 'ef78b821-e51d-4fdd-ac17-70c0d254eab2'

def event(name='linux-probe-nodeport-qualification', uid=UID, namespace='pf-worker-test', code=0):
    return json.dumps({'exit': code, 'args': ['kubectl', 'create', '-f', '-'], 'stdout': json.dumps({'kind': 'Service', 'metadata': {'name': name, 'namespace': namespace, 'uid': uid}})})

class CleanupTests(unittest.TestCase):
    def test_recorded_uid(self):
        self.assertEqual(m.recorded_services([event()]), {'linux-probe-nodeport-qualification': UID})
    def test_failed_create_is_not_authority(self):
        with self.assertRaises(ValueError): m.recorded_services([event(code=1)])
    def test_replaced_service_record_refused(self):
        with self.assertRaises(ValueError): m.recorded_services([event(), event(uid='54ad9713-5933-446b-8842-31cdce9ef348')])
    def test_rejects_other_namespace_or_path(self):
        for values in [{'namespace': 'default'}, {'name': '../other'}, {'uid': 'not-a-uid'}]:
            with self.subTest(values=values), self.assertRaises(ValueError): m.recorded_services([event(**values)])
    def test_duplicate_same_uid_is_one_service(self):
        self.assertEqual(len(m.recorded_services([event(), event()])), 1)
    def test_api_delete_has_uid_precondition(self):
        body=m.delete_options(UID)
        self.assertEqual(body, {'apiVersion': 'v1', 'kind': 'DeleteOptions', 'preconditions': {'uid': UID}})

if __name__ == '__main__': unittest.main()
