#!/usr/bin/env python3.12
"""Offline evidence tests; no Go compiler, API, or guest commands."""
import importlib.util
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-minikube-package.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class Evidence(unittest.TestCase):
    def events(self):
        events = []
        for pkg, names in m.REQUIRED.items():
            events.append(dict(Action='start', Package=pkg))
            for name in sorted(names or {'TestExistingDriverCase'}):
                events.extend(dict(Action=a, Package=pkg, Test=name) for a in ('run', 'pass'))
            events.append(dict(Action='pass', Package=pkg))
        return events

    def log(self, events):
        return '===> Testing packages\n' + '\n'.join(map(json.dumps, events))

    def test_complete_both_packages(self):
        result = m.verify_go_tests(self.log(self.events()))
        self.assertEqual(set(result), set(m.REQUIRED))
        self.assertEqual(set(result[m.QEMU_PACKAGE]), m.REQUIRED[m.QEMU_PACKAGE])

    def test_each_required_test_missing(self):
        for name in m.REQUIRED[m.QEMU_PACKAGE] | m.REQUIRED[m.QEMU_REGISTRY_PACKAGE]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                m.verify_go_tests(self.log([e for e in self.events() if e.get('Test') != name]))

    def test_either_package_missing_or_incomplete(self):
        for pkg in m.REQUIRED:
            for omit_all in (False, True):
                events = [e for e in self.events() if not (e['Package'] == pkg and (omit_all or (e['Action'] == 'pass' and 'Test' not in e)))]
                with self.subTest(pkg=pkg, omit_all=omit_all), self.assertRaises(ValueError):
                    m.verify_go_tests(self.log(events))

    def test_skipped_failed_package_or_test(self):
        for pkg in m.REQUIRED:
            for action in ('fail', 'skip'):
                for test_event in (True, False):
                    events = self.events()
                    event = next(e for e in events if e['Package'] == pkg and e['Action'] == 'pass' and ('Test' in e) == test_event)
                    event['Action'] = action
                    with self.subTest(pkg=pkg, action=action, test=test_event), self.assertRaises(ValueError):
                        m.verify_go_tests(self.log(events))

    def test_first_failed_package_not_hidden_by_second_pass(self):
        events = self.events()
        next(e for e in events if e['Package'] == m.QEMU_PACKAGE and e['Action'] == 'pass' and 'Test' not in e)['Action'] = 'fail'
        with self.assertRaises(ValueError): m.verify_go_tests(self.log(events))

    def test_driver_zero_tests_not_success(self):
        with self.assertRaises(ValueError):
            m.verify_go_tests(self.log([e for e in self.events() if e['Package'] != m.DRIVER_PACKAGE or 'Test' not in e]))

    def test_extra_test_must_finish(self):
        events = self.events()
        index = next(i for i,e in enumerate(events) if e['Package'] == m.QEMU_PACKAGE and e['Action'] == 'pass' and 'Test' not in e)
        events.insert(index, dict(Action='run', Package=m.QEMU_PACKAGE, Test='TestAdditional'))
        with self.assertRaises(ValueError): m.verify_go_tests(self.log(events))
        events.insert(index+1, dict(Action='pass', Package=m.QEMU_PACKAGE, Test='TestAdditional'))
        self.assertIn('TestAdditional', m.verify_go_tests(self.log(events))[m.QEMU_PACKAGE])

    def test_duplicate_terminal_and_post_completion_event(self):
        for event in (self.events()[-1], dict(Action='output', Package=m.DRIVER_PACKAGE, Output='late')):
            with self.assertRaises(ValueError): m.verify_go_tests(self.log(self.events()+[event]))

    def test_malformed_json_and_plaintext_pass(self):
        for log in (self.log(self.events())+'\n{"Action":', 'ok k8s.io/minikube/pkg/drivers/qemu\nPASS\n'):
            with self.assertRaises(ValueError): m.verify_go_tests(log)

    def test_missing_start_or_unstarted_test_completion(self):
        events = self.events()
        for removed in (0, 1):
            with self.assertRaises(ValueError): m.verify_go_tests(self.log(events[:removed]+events[removed+1:]))

    def test_explicit_candidate_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            for actual, requested in ((24,24),(23,24),(24,23),(23,23)):
                (port/'Makefile').write_text('PORTREVISION=\t'+str(actual)+'\n')
                if actual == requested: self.assertEqual(m.validate_candidate_revision(port,requested),actual)
                else:
                    with self.assertRaises(ValueError): m.validate_candidate_revision(port,requested)
            for contents in ('', 'PORTREVISION=${REV}\n', 'PORTREVISION=22\nPORTREVISION=21\n'):
                (port/'Makefile').write_text(contents)
                with self.assertRaises(ValueError): m.validate_candidate_revision(port,24)

    def test_go_bindata_is_an_overridable_build_input(self):
        with tempfile.TemporaryDirectory() as directory:
            port=Path(directory); makefile=port/'Makefile'
            makefile.write_text('GO_BINDATA?=\t${LOCALBASE}/bin/go-bindata\nA=${GO_BINDATA} B=${GO_BINDATA}\n')
            m.validate_go_bindata_override(port)
            makefile.write_text('A=${LOCALBASE}/bin/go-bindata\n')
            with self.assertRaisesRegex(ValueError, 'GO_BINDATA'):
                m.validate_go_bindata_override(port)

    def test_pinned_offline_inventory_and_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); manifest=root/'inventory.json'; manifest.write_text(json.dumps({'path':'expected'}))
            digest=m.sha(manifest)
            with patch.object(m, 'validate_offline', return_value={'path':'expected'}):
                self.assertEqual(m.verify_offline_manifest(root,manifest,digest),{'path':'expected'})
                with self.assertRaises(ValueError):m.verify_offline_manifest(root,manifest,'0'*64)
            with patch.object(m, 'validate_offline', return_value={'path':'changed'}):
                with self.assertRaises(ValueError):m.verify_offline_manifest(root,manifest,digest)
            with patch.object(m, 'validate_offline', return_value={'path':'expected'}):
                manifest.write_text('{}')
                with self.assertRaises(ValueError):m.verify_offline_manifest(root,manifest,digest)

    def test_offline_make_args_have_no_network_fallback(self):
        args=m.offline_make_args(Path('/usr/obj/proof/distfiles'))
        self.assertEqual(args, ['DISTDIR=/usr/obj/proof/distfiles', 'GO_GOPROXY=file:///usr/obj/proof/distfiles/go/sysutils_minikube/pkg/mod/cache/download', 'GO_GOSUMDB=off', 'FETCH_CMD=/usr/bin/false'])

    def test_offline_inventory_rejects_symlink_and_detects_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); f=root/'file'; f.write_text('one')
            before=m.offline_inventory(root); f.write_text('two')
            self.assertNotEqual(m.offline_inventory(root),before)
            (root/'link').symlink_to(f)
            with self.assertRaises(ValueError): m.offline_inventory(root)

    def test_missing_offline_archive_or_proxy_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError): m.validate_offline(Path(directory))

if __name__ == '__main__': unittest.main(verbosity=2)
