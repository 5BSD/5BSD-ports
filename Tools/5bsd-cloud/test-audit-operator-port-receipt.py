#!/usr/bin/env python3.12
"""Focused offline tests for operator port receipt freshness checks."""
import importlib.util
import json
from pathlib import Path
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
            with self.assertRaisesRegex(ValueError, 'lacks port_inputs'):
                audit_module.audit(port, receipt_path)

    def test_distversion_ports_are_parsed(self):
        with tempfile.TemporaryDirectory() as directory:
            port, _ = self.fixture(Path(directory))
            (port/'Makefile').write_text('PORTNAME=k9s\nDISTVERSION=0.51.0\nPORTREVISION=7\n')
            self.assertEqual(audit_module.current_version(port), ('0.51.0', 7))


if __name__ == '__main__':
    unittest.main(verbosity=2)
