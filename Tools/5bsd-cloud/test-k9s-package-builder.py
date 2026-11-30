#!/usr/bin/env python3.12
"""Offline evidence tests for the maintained k9s package qualification runner."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('builder', Path(__file__).with_name('build-k9s-package.py'))
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class K9sQualificationEvidence(unittest.TestCase):
    def events(self):
        out = []
        for pkg, tests in builder.REQUIRED_TESTS.items():
            out.append({'Package': pkg, 'Action': 'start'})
            for test in sorted(tests):
                out.extend({'Package': pkg, 'Action': action, 'Test': test}
                           for action in ('run', 'pass'))
            out.append({'Package': pkg, 'Action': 'pass'})
        return out

    def log(self, events):
        return '===> Testing ./internal/...\n'+'\n'.join(json.dumps(event) for event in events)

    def test_complete_selected_packages_and_named_cases(self):
        result = builder.verify_go_tests(self.log(self.events()))
        self.assertEqual(set(result), set(builder.REQUIRED_TESTS))
        for pkg, names in builder.REQUIRED_TESTS.items():
            self.assertTrue(names <= set(result[pkg]))

    def test_rejects_missing_package_and_named_case(self):
        events = self.events()
        for pkg in builder.REQUIRED_TESTS:
            with self.subTest(package=pkg):
                missing = [e for e in events if e['Package'] != pkg]
                with self.assertRaises(ValueError):
                    builder.verify_go_tests(self.log(missing))
        required = next(iter(builder.REQUIRED_TESTS[builder.MODULE+'/internal/port']))
        missing_case = [e for e in events if e.get('Test') != required]
        with self.assertRaisesRegex(ValueError, 'missing required'):
            builder.verify_go_tests(self.log(missing_case))

    def test_rejects_failed_skipped_and_unfinished_tests(self):
        for action in ('fail', 'skip'):
            events = self.events()
            event = next(e for e in events if e.get('Test'))
            event['Action'] = action
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'failure or skip'):
                builder.verify_go_tests(self.log(events))
        events = self.events()
        event = next(e for e in events if e.get('Test') and e['Action'] == 'pass')
        events.remove(event)
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            builder.verify_go_tests(self.log(events))

    def test_rejects_duplicate_or_post_terminal_events(self):
        for events in (self.events()+[self.events()[0]],
                       self.events()+[{'Package': next(iter(builder.REQUIRED_TESTS)), 'Action':'output'}]):
            with self.assertRaises(ValueError):
                builder.verify_go_tests(self.log(events))

    def test_rejects_malformed_json_and_unexpected_packages(self):
        with self.assertRaisesRegex(ValueError, 'malformed'):
            builder.verify_go_tests(self.log(self.events())+'\n{"Action":')
        events = self.events()+[{'Package':'unexpected/k9s/package','Action':'start'}]
        with self.assertRaisesRegex(ValueError, 'unexpected package'):
            builder.verify_go_tests(self.log(events))

    def test_explicit_revision_8_is_required(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            for actual, expected in ((8, 8), (7, 8), (8, 7), (9, 9)):
                (port/'Makefile').write_text('PORTREVISION=\t'+str(actual)+'\n')
                if actual == expected == 8:
                    self.assertEqual(builder.validate_candidate_revision(port, expected), 8)
                else:
                    with self.assertRaises(ValueError):
                        builder.validate_candidate_revision(port, expected)

    def test_port_test_target_matches_qualification_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            port = Path(directory)
            good = ('GO_TESTTARGET= '+' '.join(builder.TEST_TARGETS)+'\n'
                    'GO_TESTFLAGS+= -count=1\n')
            (port/'Makefile').write_text(good)
            self.assertTrue(builder.validate_test_target(port))
            for bad in (good.replace('./internal/client', './...'),
                        good.replace('GO_TESTFLAGS+= -count=1\n', '')):
                (port/'Makefile').write_text(bad)
                with self.assertRaises(ValueError):
                    builder.validate_test_target(port)

    def test_offline_inventory_matches_distinfo_and_proxy_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            port = root/'port'; port.mkdir()
            (port/'distinfo').write_text('SHA256 (go/sysutils_k9s/k9s-v0.51.0/v0.51.0.mod) = '+'a'*64+'\n'
                                        'SHA256 (go/sysutils_k9s/k9s-v0.51.0/v0.51.0.zip) = '+'b'*64+'\n')
            offline = root/'offline'
            dist = offline/'go/sysutils_k9s/k9s-v0.51.0'; dist.mkdir(parents=True)
            (dist/'v0.51.0.mod').write_bytes(b'a'*1)
            (dist/'v0.51.0.zip').write_bytes(b'b'*1)
            cache = offline/'go/sysutils_k9s/pkg/mod/cache/download/example/module/@v'
            cache.mkdir(parents=True); (cache/'v1.zip').write_bytes(b'cache')
            # Use actual distinfo digests for the fixture content.
            import hashlib
            lines = []
            for name in ('v0.51.0.mod', 'v0.51.0.zip'):
                lines.append('SHA256 (go/sysutils_k9s/k9s-v0.51.0/'+name+') = '+hashlib.sha256((dist/name).read_bytes()).hexdigest())
            (port/'distinfo').write_text('\n'.join(lines)+'\n')
            self.assertTrue(builder.validate_offline(offline, port))
            (dist/'v0.51.0.zip').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'differs from distinfo'):
                builder.validate_offline(offline, port)

    def test_inventory_manifest_is_hash_pinned_and_symlink_free(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); port = root/'port'; port.mkdir()
            offline = root/'offline'; offline.mkdir()
            (offline/'only').write_text('input')
            manifest = root/'manifest.json'
            manifest.write_text(json.dumps(builder.tree_inventory(offline)))
            import hashlib
            digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
            # Minimal valid input set for this test's fake port.
            (port/'distinfo').write_text('SHA256 (only) = '+builder.sha(offline/'only')+'\n')
            cache = offline/'go/sysutils_k9s/pkg/mod/cache/download/x.zip'
            cache.parent.mkdir(parents=True); cache.write_text('cache')
            manifest.write_text(json.dumps(builder.tree_inventory(offline)))
            digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
            self.assertEqual(builder.verify_offline_manifest(offline, port, manifest, digest), builder.tree_inventory(offline))
            with self.assertRaisesRegex(ValueError, 'manifest digest'):
                builder.verify_offline_manifest(offline, port, manifest, '0'*64)
            (offline/'link').symlink_to(offline/'only')
            with self.assertRaisesRegex(ValueError, 'symlinks'):
                builder.validate_offline(offline, port)

    def test_proxy_is_local_and_fetch_fallback_disabled(self):
        args = builder.offline_make_args(Path('/usr/obj/proof/distfiles'))
        self.assertIn('GO_GOPROXY=file:///usr/obj/proof/distfiles/go/sysutils_k9s/pkg/mod/cache/download', args)
        self.assertIn('GO_GOSUMDB=off', args)
        self.assertIn('FETCH_CMD=/usr/bin/false', args)


if __name__ == '__main__':
    unittest.main(verbosity=2)
