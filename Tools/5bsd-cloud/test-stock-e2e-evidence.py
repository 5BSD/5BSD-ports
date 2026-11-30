#!/usr/bin/env python3
import copy
import unittest
from stock_e2e_evidence import observe_pod, validate_pods, wait_for_readyz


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


class ReadonlyEvidenceTests(unittest.TestCase):
    def records(self):
        result = {}
        for readonly in (False, True):
            name = 'busybox-readonly-'+str(readonly).lower()+'-test'
            pod = {'metadata': {'name': name, 'namespace': 'security-context-test-1'},
                   'spec': {'nodeName': 'worker', 'containers': [
                       {'name': name, 'command': ['sh', '-c', 'touch checkfile'],
                        'securityContext': {'readOnlyRootFilesystem': readonly}}]},
                   'status': {'phase': 'Failed' if readonly else 'Succeeded',
                              'containerStatuses': [
                                  {'name': name, 'containerID': 'cri://'+name,
                                   'imageID': 'sha256:fixture', 'restartCount': 0,
                                   'state': {'terminated': {
                                       'exitCode': 1 if readonly else 0,
                                       'reason': 'Error' if readonly else 'Completed'}}}]}}
            result[str(readonly)] = observe_pod({}, pod)
        return result

    def check(self, records):
        validate_pods(records, 'worker', {'security-context-test-': 2}, 'readonly-rootfs')

    def test_opposite_write_results_required(self):
        self.check(self.records())
        records = self.records()
        records['True']['phase'] = 'Succeeded'
        with self.assertRaises(ValueError): self.check(records)

    def test_crash_or_oom_is_not_readonly_enforcement(self):
        for code, reason in ((137, 'OOMKilled'), (139, 'Error'), (0, 'Completed')):
            records = self.records()
            name = records['True']['container_names'][0]
            records['True']['terminated'][name] = {'exitCode': code, 'reason': reason}
            with self.subTest(code=code):
                with self.assertRaises(ValueError): self.check(records)

    def test_startup_failure_is_not_readonly_enforcement(self):
        records = self.records()
        records['True']['terminated'] = {}
        records['True']['container_ids_seen'] = {}
        with self.assertRaises(ValueError): self.check(records)

    def test_writable_control_must_succeed(self):
        records = self.records()
        records['False']['phase'] = 'Failed'
        with self.assertRaises(ValueError): self.check(records)

    def test_both_settings_required(self):
        records = self.records()
        records['True'] = copy.deepcopy(records['False'])
        with self.assertRaises(ValueError): self.check(records)

    def test_altered_command_restart_or_replacement_rejected(self):
        for change in ('command', 'restart', 'replacement'):
            records = self.records()
            pod = records['True'];name = pod['container_names'][0]
            if change == 'command': pod['commands'][name] = ['false']
            elif change == 'restart': pod['max_restart_count'] = 1
            else: pod['container_ids_seen'][name].append('cri://replacement')
            with self.subTest(change=change):
                with self.assertRaises(ValueError): self.check(records)


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.budgets = []

    def sleep(self, duration):
        self.now += duration

    def wait(self, outcomes, timeout=30):
        outcomes = iter(outcomes)
        def probe(budget):
            self.budgets.append(budget)
            return next(outcomes)
        wait_for_readyz(probe, timeout=timeout, interval=5,
                        clock=lambda: self.now, sleep=self.sleep)

    def test_transient_failure_requires_two_consecutive_healthy_responses(self):
        self.wait([False, True, False, True, True])
        self.assertEqual(len(self.budgets), 5)
        self.assertEqual(self.now, 20)

    def test_persistent_failure_never_passes(self):
        with self.assertRaises(TimeoutError):
            self.wait([False] * 10, timeout=12)
        self.assertEqual(self.budgets, [12, 7, 2])
        self.assertEqual(self.now, 12)

    def test_healthy_response_after_deadline_does_not_pass(self):
        def probe(budget):
            self.now += budget
            return True
        with self.assertRaises(TimeoutError):
            wait_for_readyz(probe, timeout=10, clock=lambda: self.now, sleep=self.sleep)

    def test_unexpected_probe_error_is_not_hidden(self):
        def probe(budget):
            raise ValueError('broken probe')
        with self.assertRaisesRegex(ValueError, 'broken probe'):
            wait_for_readyz(probe, clock=lambda: self.now, sleep=self.sleep)


if __name__ == '__main__':
    unittest.main()
