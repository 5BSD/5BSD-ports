#!/usr/bin/env python3.12
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('qualifier', Path(__file__).with_name('qualify-kubectl-rev5.py'))
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)

class GoEvidence(unittest.TestCase):
    def events(self, negative=False):
        events = [dict(Action='start', Package=q.PACKAGE)]
        names = [q.REGRESSION] if negative else sorted(q.REQUIRED)
        for name in names:
            events.append(dict(Action='run', Package=q.PACKAGE, Test=name))
            if negative:
                events.append(dict(Action='output', Package=q.PACKAGE, Test=name,
                                   Output='websocket_close_deadline_test.go:65: idle stream half-close: write tcp 127.0.0.1:1->127.0.0.1:2: i/o timeout\n'))
            events.append(dict(Action='fail' if negative else 'pass', Package=q.PACKAGE, Test=name))
        events.append(dict(Action='fail' if negative else 'pass', Package=q.PACKAGE))
        return events
    def log(self, events):
        return '=== RUN\n' + '\n'.join(json.dumps(event) for event in events)
    def test_expected_pristine_failure(self):
        self.assertEqual(q.verify_go(self.log(self.events(True)), 1, True)['result'], 'EXPECTED_DEADLINE_FAILURE')
    def test_patched_full_package_pass_requires_regressions(self):
        self.assertEqual(q.verify_go(self.log(self.events()), 0)['result'], 'PASS')
    def test_pristine_rejects_unrelated_failures(self):
        events = self.events(True)
        events[2]['Output'] = 'panic: unrelated\n'
        with self.assertRaises(ValueError): q.verify_go(self.log(events), 1, True)
        events = self.events(True)
        events[2]['Output'] = 'websocket_close_deadline_test.go:65: idle stream half-close: connection refused\n'
        with self.assertRaises(ValueError): q.verify_go(self.log(events), 1, True)
    def test_pass_rejects_missing_tests_skips_and_bad_exit(self):
        for events, code in ((self.events()[:-1], 0), (self.events(), 1)):
            with self.assertRaises(ValueError): q.verify_go(self.log(events), code)
        events = self.events()
        events[2]['Action'] = 'skip'
        with self.assertRaises(ValueError): q.verify_go(self.log(events), 0)
    def test_rejects_incomplete_or_duplicate_events(self):
        events = self.events()
        for broken in (events[1:], events + [events[-1]], events[:2] + [events[1]] + events[2:]):
            with self.assertRaises(ValueError): q.verify_go(self.log(broken), 0)
    def test_rejects_events_after_package_terminal(self):
        events = self.events() + [dict(Action='output', Package=q.PACKAGE, Output='late\n')]
        with self.assertRaises(ValueError): q.verify_go(self.log(events), 0)
    def test_rejects_other_package_failure(self):
        events = self.events() + [dict(Action='fail', Package='another/package')]
        with self.assertRaises(ValueError): q.verify_go(self.log(events), 0)

class BuildIdentity(unittest.TestCase):
    def test_package_filename_matches_port_revision(self):
        self.assertIn('PORTREVISION=\\s*5', Path(q.__file__).read_text())
        self.assertEqual(q.PKG_FILENAME, 'kubectl-1.37.1_5.pkg')

class PackageEvidence(unittest.TestCase):
    def test_artifact_presence_hashes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pkg, binary = root / 'kubectl.pkg', root / 'kubectl'
            pkg.write_bytes(b'package')
            binary.write_bytes(b'binary')
            with patch.object(q.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=b'binary', stderr=b'')):
                result = q.verify_package(pkg, binary, root)
            self.assertEqual(result['result'], 'PASS')
            self.assertEqual(result['package_sha256'], q.sha(pkg))
            self.assertEqual(result['binary_sha256'], q.sha(binary))
            self.assertEqual(result['package_payload_sha256'], q.sha(binary))
    def test_payload_mismatch_and_outside_package_root_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pkg, binary = root / 'kubectl.pkg', root / 'kubectl'
            pkg.write_bytes(b'package')
            binary.write_bytes(b'binary')
            with patch.object(q.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=b'wrong', stderr=b'')):
                with self.assertRaises(ValueError): q.verify_package(pkg, binary, root)
            with patch.object(q.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=b'binary', stderr=b'')):
                with self.assertRaises(ValueError): q.verify_package(pkg, binary, root / 'elsewhere')
    def test_empty_or_missing_artifact_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pkg, binary = root / 'kubectl.pkg', root / 'kubectl'
            pkg.write_bytes(b'')
            binary.write_bytes(b'binary')
            with patch.object(q.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=b'binary', stderr=b'')):
                with self.assertRaises(ValueError): q.verify_package(pkg, binary, root)
                pkg.write_bytes(b'package')
                binary.unlink()
                with self.assertRaises(ValueError): q.verify_package(pkg, binary, root)

if __name__ == '__main__':
    unittest.main(verbosity=2)
