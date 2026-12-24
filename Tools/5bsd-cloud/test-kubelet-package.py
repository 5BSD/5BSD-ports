#!/usr/bin/env python3.12
"""Offline checks for false-green Go test evidence and explicit revision guard."""
import importlib.util
import json
from pathlib import Path
import shlex
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-kubelet-package.py'))
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
PACKAGE = 'k8s.io/kubernetes/pkg/kubelet/cadvisor'


def event(action, test=None, package=PACKAGE):
    data = {'Action': action, 'Package': package}
    if test:
        data['Test'] = test
    return json.dumps(data)


class Evidence(unittest.TestCase):
    def test_complete_manager_subtree_pass_and_skip_reporting(self):
        prefix = 'k8s.io/kubernetes/pkg/kubelet/cm'
        log = '\n'.join([
            json.dumps({'Action':'pass','Package':prefix,'Test':'TestPolicy'}),
            json.dumps({'Action':'pass','Package':prefix}),
            json.dumps({'Action':'skip','Package':prefix+'/device','Test':'TestPlatformSkip'}),
            json.dumps({'Action':'pass','Package':prefix+'/device'}),
        ])
        self.assertEqual(builder.verify_go_subtree(log, prefix), {
            'passed_packages':[prefix, prefix+'/device'],
            'skipped_packages':[], 'skipped_tests':['TestPlatformSkip']})

    def test_manager_subtree_rejects_package_or_test_failure(self):
        prefix = 'k8s.io/kubernetes/pkg/kubelet/cm/'
        for events in (
            [{'Action':'fail','Package':prefix}],
            [{'Action':'pass','Package':prefix}, {'Action':'fail','Package':prefix+'device','Test':'TestBad'}],
            [{'Action':'pass','Package':'k8s.io/kubernetes/pkg/other'}],
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                builder.verify_go_subtree('\n'.join(map(json.dumps, events)), prefix)

    def test_policy_test_regex_survives_the_ports_shell(self):
        self.assertEqual(shlex.split(builder.policy_test_flag()),
                         ['-run='+builder.POLICY_TEST_PATTERN])

    def test_static_cpu_placement_is_a_required_package_gate(self):
        required = {
            'TestFreeBSDResourcePolicies',
            'TestSetFreeBSDCPUAffinity',
            'TestFreeBSDStaticCPUAdmissionToJailAffinity',
        }
        self.assertTrue(required.issubset(builder.POLICY_TESTS))

    def test_linux_pod_os_admission_is_a_required_package_gate(self):
        self.assertEqual(builder.OS_ADMISSION_TESTS,
                         {'TestRejectPodAdmissionBasedOnOSFieldForOS'})

    def test_real_named_completion(self):
        log = '\n'.join(['make preamble', event('run', 'TestA'), event('pass', 'TestA'), event('pass')])
        self.assertEqual(builder.verify_go_tests(log, PACKAGE, {'TestA'}), ['TestA'])

    def test_false_green_variants(self):
        for name, events in {
            'empty': [],
            'no tests': [event('pass')],
            'pass without run': [event('pass', 'TestA'), event('pass')],
            'missing package': [event('run', 'TestA'), event('pass', 'TestA')],
            'skipped': [event('run', 'TestA'), event('skip', 'TestA'), event('pass')],
            'failed': [event('run', 'TestA'), event('fail', 'TestA'), event('pass')],
            'wrong package': [event('run', 'TestA', 'elsewhere'), event('pass', 'TestA', 'elsewhere'), event('pass', package='elsewhere')],
            'unfinished subtest': [event('run', 'TestA'), event('run', 'TestA/child'), event('pass', 'TestA'), event('pass')],
            'duplicate package': [event('run', 'TestA'), event('pass', 'TestA'), event('pass'), event('pass')],
        }.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                builder.verify_go_tests('\n'.join(events), PACKAGE, {'TestA'})

    def test_revision_must_be_literal_and_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            port = Path(tmp)
            for value, expected in [('PORTREVISION=\t6\n', 6), ('PORTREVISION=7\n', 7),
                                    ('PORTREVISION=${OTHER}\n', None),
                                    ('PORTREVISION=6\nPORTREVISION=7\n', None)]:
                (port/'Makefile').write_text(value)
                if expected is None:
                    with self.assertRaises(ValueError):
                        builder.port_revision(port)
                else:
                    self.assertEqual(builder.port_revision(port), expected)


if __name__ == '__main__':
    unittest.main()
