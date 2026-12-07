#!/usr/bin/env python3.12
"""Offline checks for false-green Go test evidence and explicit revision guard."""
import importlib.util
import json
from pathlib import Path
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
        self.assertEqual(builder.verify_go_subtree(log, prefix, {'TestPlatformSkip'}), {
            'passed_packages':[prefix, prefix+'/device'],
            'skipped_packages':[], 'skipped_tests':['TestPlatformSkip']})

    def test_subtree_gate_fails_on_any_unlisted_skipped_test(self):
        prefix = 'k8s.io/kubernetes/pkg/kubelet/cm'
        log = '\n'.join([
            json.dumps({'Action':'pass','Package':prefix}),
            json.dumps({'Action':'skip','Package':prefix+'/device','Test':'TestOther'}),
            json.dumps({'Action':'pass','Package':prefix+'/device'}),
        ])
        for allowed in (frozenset(), {builder.SUBTREE_SKIP_PATTERN.strip('^$')}):
            with self.subTest(allowed=allowed), self.assertRaisesRegex(
                    ValueError, 'unexpected skipped tests in subtree: .*device.TestOther'):
                builder.verify_go_subtree(log, prefix, allowed)
        # A package with no test files is a package-level skip, not a skipped test.
        nofiles = '\n'.join([json.dumps({'Action':'pass','Package':prefix}),
                             json.dumps({'Action':'skip','Package':prefix+'/empty'})])
        self.assertEqual(builder.verify_go_subtree(nofiles, prefix)['skipped_packages'], [prefix+'/empty'])

    def test_subtree_skip_flag_is_exactly_the_staged_e5_test(self):
        self.assertEqual(builder.SUBTREE_SKIP_PATTERN,
                         '^TestFreeBSDStaticCPUAdmissionToJailAffinity$')
        command = builder.go_test_command('./pkg/kubelet/cm/...', 16, serial=True,
                                          skip=builder.SUBTREE_SKIP_PATTERN)
        index = command.index('-skip')
        self.assertEqual(command[index:index+3],
                         ['-skip', '^TestFreeBSDStaticCPUAdmissionToJailAffinity$',
                          './pkg/kubelet/cm/...'])
        self.assertEqual(command.count('-skip'), 1)
        self.assertNotIn('-skip', builder.go_test_command('./pkg/kubelet/cadvisor', 16))
        self.assertNotIn('-skip', builder.go_test_command(
            './pkg/kubelet/cm', 16, run=builder.POLICY_TEST_PATTERN))

    def test_manager_subtree_rejects_package_or_test_failure(self):
        prefix = 'k8s.io/kubernetes/pkg/kubelet/cm/'
        for events in (
            [{'Action':'fail','Package':prefix}],
            [{'Action':'pass','Package':prefix}, {'Action':'fail','Package':prefix+'device','Test':'TestBad'}],
            [{'Action':'pass','Package':'k8s.io/kubernetes/pkg/other'}],
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                builder.verify_go_subtree('\n'.join(map(json.dumps, events)), prefix)

    def test_policy_gate_runs_go_test_directly_with_its_exact_filter(self):
        command = builder.go_test_command('./pkg/kubelet/cm', 16, run=builder.POLICY_TEST_PATTERN)
        self.assertEqual(command[:5], ['nice', '-n', '20', builder.GO_BIN, 'test'])
        self.assertEqual(command[-3:], ['-run', builder.POLICY_TEST_PATTERN, './pkg/kubelet/cm'])
        self.assertIn('-json', command)
        self.assertIn('-count=1', command)
        self.assertIn('-p=16', command)
        self.assertFalse(any(arg.startswith('GO_TEST') for arg in command))
        for name in builder.POLICY_TESTS:
            self.assertRegex(name, '^' + builder.POLICY_TEST_PATTERN + '$')

    def test_cadvisor_gate_runs_the_whole_package_directly(self):
        command = builder.go_test_command('./pkg/kubelet/cadvisor', 16)
        self.assertNotIn('-run', command)
        self.assertEqual(command[-1], './pkg/kubelet/cadvisor')
        self.assertEqual(builder.go_test_command('./pkg/kubelet/cm/...', 16, serial=True)[-3:],
                         ['-p=1', '-parallel=1', './pkg/kubelet/cm/...'][-3:])

    def test_go_test_environment_is_offline_and_private(self):
        env = builder.go_test_env({'PATH': '/bin'}, Path('/w'), '/t', 4)
        self.assertEqual((env['GOPROXY'], env['GOTOOLCHAIN'], env['GOMAXPROCS'],
                          env['TMPDIR'], env['GOCACHE']),
                         ('off', 'local', '4', '/t', '/w/.cache/go-build'))

    def test_port_do_test_output_cannot_satisfy_the_cadvisor_gate(self):
        # The port's do-test runs only kuberuntime and cm; that output must fail closed.
        events = [event('run', 'TestFreeBSDResourcePolicies', 'k8s.io/kubernetes/pkg/kubelet/cm'),
                  event('pass', 'TestFreeBSDResourcePolicies', 'k8s.io/kubernetes/pkg/kubelet/cm'),
                  event('pass', package='k8s.io/kubernetes/pkg/kubelet/cm')]
        with self.assertRaisesRegex(ValueError, 'missing test/package completion'):
            builder.verify_go_tests('\n'.join(events), PACKAGE, builder.CADVISOR_TESTS)

    def test_a_missing_or_skipped_cadvisor_test_fails_closed(self):
        names = sorted(builder.CADVISOR_TESTS)
        good = [e for n in names for e in (event('run', n), event('pass', n))] + [event('pass')]
        self.assertEqual(builder.verify_go_tests('\n'.join(good), PACKAGE, builder.CADVISOR_TESTS), names)
        short = [e for n in names[1:] for e in (event('run', n), event('pass', n))] + [event('pass')]
        skipped = [e for n in names[1:] for e in (event('run', n), event('pass', n))] + \
                  [event('run', names[0]), event('skip', names[0]), event('pass')]
        for log in (short, skipped):
            with self.assertRaises(ValueError):
                builder.verify_go_tests('\n'.join(log), PACKAGE, builder.CADVISOR_TESTS)

    def test_policy_gate_required_tests_are_pinned(self):
        # The jail-affinity admission test is staged for E5 and must be
        # restored here then; dropping any other test must fail this pin.
        self.assertEqual(builder.POLICY_TESTS,
                         {'TestFreeBSDResourcePolicies', 'TestSetFreeBSDCPUAffinity'})
        self.assertEqual(builder.POLICY_TEST_PATTERN,
                         '(TestFreeBSDResourcePolicies|TestSetFreeBSDCPUAffinity)')
        self.assertNotIn('TestFreeBSDStaticCPUAdmissionToJailAffinity', builder.POLICY_TEST_PATTERN)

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
