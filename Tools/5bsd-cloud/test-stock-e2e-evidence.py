#!/usr/bin/env python3
import copy
import unittest
from stock_e2e_evidence import observe_pod, validate_pods


class EvidenceTests(unittest.TestCase):
    def pod(self, phase='Running'):
        return {'metadata': {'name': 'pod-secrets-test', 'namespace': 'secrets-test'},
                'spec': {'nodeName': 'worker', 'containers': [{'name': 'one'}, {'name': 'two'}]},
                'status': {'phase': phase, 'containerStatuses': [
                    {'name': n, 'containerID': 'cri://' + n, 'imageID': 'sha256:fixture',
                     'ready': phase == 'Running', 'restartCount': 0,
                     'state': {'running': {}} if phase == 'Running' else {'terminated': {'exitCode': 0}}}
                    for n in ['one', 'two']]}}

    def validate(self, record, lifecycle='continuous'):
        validate_pods({'uid': record}, 'worker', {'secrets-': 1}, lifecycle)

    def test_continuous_survives_expected_cleanup_termination(self):
        record = observe_pod({}, self.pod())
        terminal = self.pod('Failed')
        terminal['status']['containerStatuses'][0]['state'] = {'terminated': {'exitCode': 137}}
        self.validate(observe_pod(record, terminal))

    def test_success_requires_success_phase(self):
        self.validate(observe_pod({}, self.pod('Succeeded')), 'succeeded')
        with self.assertRaises(ValueError):
            self.validate(observe_pod({}, self.pod()), 'succeeded')

    def test_partial_readiness_is_insufficient(self):
        for mutate in [lambda p: p['status']['containerStatuses'].pop(),
                       lambda p: p['status']['containerStatuses'][0].update(ready=False),
                       lambda p: p['status']['containerStatuses'][0].pop('imageID')]:
            pod = self.pod(); mutate(pod)
            with self.assertRaises(ValueError):
                self.validate(observe_pod({}, pod))

    def test_replacement_or_restart_rejected(self):
        first = observe_pod({}, self.pod())
        for change in [{'containerID': 'cri://replacement'}, {'restartCount': 1}]:
            pod = self.pod(); pod['status']['containerStatuses'][0].update(change)
            with self.assertRaises(ValueError):
                self.validate(observe_pod(first, pod))

    def test_wrong_node_and_missing_family_rejected(self):
        record = observe_pod({}, self.pod())
        with self.assertRaises(ValueError):
            validate_pods({'uid': record}, 'other-worker', {'secrets-': 1}, 'continuous')
        with self.assertRaises(ValueError):
            validate_pods({'uid': record}, 'worker', {'configmap-': 1}, 'continuous')

    def test_observation_does_not_mutate_previous_ids(self):
        first = observe_pod({}, self.pod()); saved = copy.deepcopy(first)
        pod = self.pod(); pod['status']['containerStatuses'][0]['containerID'] = 'cri://new'
        observe_pod(first, pod)
        self.assertEqual(first, saved)


if __name__ == '__main__':
    unittest.main()
