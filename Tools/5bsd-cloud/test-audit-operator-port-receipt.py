#!/usr/bin/env python3.12
"""Focused offline tests for operator port receipt freshness checks."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('audit', Path(__file__).with_name('audit-operator-port-receipt.py'))
audit_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit_module)


class ReceiptFreshness(unittest.TestCase):
    def fixture(self, root):
        port = root/'sysutils/kubectl'
        (port/'files').mkdir(parents=True)
        (port/'Makefile').write_text('PORTNAME=\tkubectl\nPORTVERSION=\t1.37.1\nPORTREVISION=\t4\n')
        (port/'distinfo').write_text('distfile checksum\n')
        (port/'files/patch-example').write_text('source patch\n')
        receipt = root/'result.json'
        return port, receipt

    def test_exact_port_source_matches_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            port, receipt_path = self.fixture(Path(directory))
            receipt_path.write_text(json.dumps({'result':'PASS', 'port_inputs':audit_module.port_inputs(port)}))
            result = audit_module.audit(port, receipt_path)
            self.assertTrue(result['source_matches'])
            self.assertEqual(result['current_version'], '1.37.1')
            self.assertEqual(result['current_portrevision'], 4)

    def test_revision_or_patch_change_marks_old_receipt_stale(self):
        with tempfile.TemporaryDirectory() as directory:
            port, receipt_path = self.fixture(Path(directory))
            receipt_path.write_text(json.dumps({'result':'PASS', 'port_inputs':audit_module.port_inputs(port)}))
            (port/'Makefile').write_text((port/'Makefile').read_text().replace('PORTREVISION=\t4', 'PORTREVISION=\t5'))
            (port/'files/patch-example').write_text('new source patch\n')
            result = audit_module.audit(port, receipt_path)
            self.assertFalse(result['source_matches'])
            self.assertEqual(set(result['differing_inputs']), {'Makefile', 'files/patch-example'})

    def test_missing_source_inventory_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            port, receipt_path = self.fixture(Path(directory))
            receipt_path.write_text(json.dumps({'result':'PASS'}))
            with self.assertRaisesRegex(ValueError, 'sibling request.json'):
                audit_module.audit(port, receipt_path)

    def test_legacy_queue_receipt_checks_declared_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            port, receipt_path = self.fixture(root)
            makefile = str(port/'Makefile')
            patch = str(port/'files/patch-example')
            request = {
                'command':['timeout', '60', 'make', '-C', str(port), 'package'],
                'inputs_sha256':{makefile:audit_module.sha(Path(makefile)),
                                 patch:audit_module.sha(Path(patch))},
                'source_state':{'head':'abc123'},
            }
            (root/'request.json').write_text(json.dumps(request))
            receipt_path.write_text(json.dumps({'result':'PASS'}))
            result = audit_module.audit(port, receipt_path)
            self.assertIsNone(result['source_matches'])
            self.assertTrue(result['declared_inputs_match'])
            self.assertEqual(result['inventory_scope'], 'declared_build_inputs')
            self.assertEqual(result['source_head_at_build'], 'abc123')
            (port/'files/patch-new').write_text('not present in the receipt\n')
            result = audit_module.audit(port, receipt_path)
            self.assertIsNone(result['source_matches'])
            self.assertTrue(result['declared_inputs_match'])
            (port/'files/patch-example').write_text('mutated patch\n')
            result = audit_module.audit(port, receipt_path)
            self.assertIsNone(result['source_matches'])
            self.assertFalse(result['declared_inputs_match'])
            self.assertEqual(len(result['differing_inputs']), 1)
            self.assertTrue(result['differing_inputs'][0].endswith('/files/patch-example'))

    def test_legacy_request_for_another_port_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            port, receipt_path = self.fixture(root)
            (root/'request.json').write_text(json.dumps({
                'command':['make', '-C', str(root/'sysutils/other'), 'package'],
                'inputs_sha256':{},
            }))
            receipt_path.write_text(json.dumps({'result':'PASS'}))
            with self.assertRaisesRegex(ValueError, 'does not build'):
                audit_module.audit(port, receipt_path)

    def test_legacy_matching_inputs_are_not_a_success_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            port, receipt_path = self.fixture(root)
            makefile = port/'Makefile'
            (root/'request.json').write_text(json.dumps({
                'command':['make', '-C', str(port), 'package'],
                'inputs_sha256':{str(makefile):audit_module.sha(makefile)},
            }))
            receipt_path.write_text(json.dumps({'result':'PASS'}))
            result = subprocess.run([sys.executable, audit_module.__file__,
                                     '--port', str(port), '--receipt', str(receipt_path)],
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIsNone(json.loads(result.stdout)['source_matches'])

    def test_legacy_receipt_reports_missing_declared_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            port, receipt_path = self.fixture(root)
            missing = str(port/'files/patch-removed')
            (root/'request.json').write_text(json.dumps({
                'command':['make', '-C', str(port), 'package'],
                'inputs_sha256':{missing:'0'*64},
            }))
            receipt_path.write_text(json.dumps({'result':'PASS'}))
            result = audit_module.audit(port, receipt_path)
            self.assertIsNone(result['source_matches'])
            self.assertFalse(result['declared_inputs_match'])
            self.assertEqual(result['differing_inputs'], [missing])

    def test_distversion_ports_are_parsed(self):
        with tempfile.TemporaryDirectory() as directory:
            port, _ = self.fixture(Path(directory))
            (port/'Makefile').write_text('PORTNAME=k9s\nDISTVERSION=0.51.0\nPORTREVISION=7\n')
            self.assertEqual(audit_module.current_version(port), ('0.51.0', 7))


if __name__ == '__main__':
    unittest.main(verbosity=2)
