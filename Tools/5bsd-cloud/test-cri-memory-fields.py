#!/usr/bin/env python3.12
"""Check that captured-memory validation rejects missing data and wrong identities."""
import copy
import runpy
from pathlib import Path
import unittest

validate = runpy.run_path(str(Path(__file__).with_name('check-cri-memory-fields.py')))['validate']


class MemoryEvidenceTests(unittest.TestCase):
    def fixture(self):
        memory = {'timestamp': '123', **{x: {'value': '4096'} for x in ('usageBytes', 'rssBytes', 'workingSetBytes')}}
        container = {'attributes': {'id': 'container-one', 'labels': {'io.kubernetes.pod.uid': 'pod-one'}}, 'memory': memory}
        pod = {'attributes': {'metadata': {'name': 'probe', 'uid': 'pod-one'}}, 'linux': {'memory': copy.deepcopy(memory), 'containers': [copy.deepcopy(container)]}}
        return {'stats': [container]}, {'stats': [pod]}, {'probe': 'pod-one'}

    def test_valid_identity_and_fields(self):
        self.assertEqual(len(validate(*self.fixture())), 1)

    def test_reject_malformed_counters(self):
        for value in (True, 4096.5, -1, 2**64, "4096.5", "-1", ""):
            with self.subTest(value=value):
                containers, pods, expected = self.fixture()
                for field in ('usageBytes', 'rssBytes', 'workingSetBytes'):
                    pods['stats'][0]['linux']['memory'][field] = {'value': value}
                with self.assertRaises(ValueError):
                    validate(containers, pods, expected)

    def test_reject_incomplete_or_misleading_evidence(self):
        for case in ('empty', 'missing-container', 'wrong-uid', 'duplicate', 'unknown-zero', 'missing-rss', 'zero-resident', 'missing-time'):
            with self.subTest(case=case):
                containers, pods, expected = self.fixture()
                memory = pods['stats'][0]['linux']['memory']
                if case == 'empty': pods['stats'] = []
                elif case == 'missing-container': containers['stats'] = []
                elif case == 'wrong-uid': pods['stats'][0]['attributes']['metadata']['uid'] = 'other'
                elif case == 'duplicate': pods['stats'] *= 2
                elif case == 'unknown-zero': memory['availableBytes'] = {'value': '0'}
                elif case == 'missing-rss': del memory['rssBytes']
                elif case == 'zero-resident': memory['usageBytes'] = {'value': '0'}
                elif case == 'missing-time': del memory['timestamp']
                with self.assertRaises(ValueError): validate(containers, pods, expected)


if __name__ == '__main__':
    unittest.main()
