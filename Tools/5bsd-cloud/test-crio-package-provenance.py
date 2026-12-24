#!/usr/bin/env python3.12
"""Exercise fresh-build package selection guards with isolated fixture reports."""
import json
from pathlib import Path
import tempfile
import unittest
from crio_build_provenance import sha, port_inputs, verify_crio_build

class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='crio-provenance-test-',dir='/usr/obj/5BSD-kubernetes-upstream')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.port=self.root/'port'; self.port.mkdir()
        (self.port/'files').mkdir();(self.port/'Makefile').write_text('fixture')
        (self.port/'files/patch-proc').write_text('procfs')
        self.archive=self.root/'fixture.pkg';self.archive.write_bytes(b'fixture package')
        self.report=self.root/'result.json'
        self.proof={x:'PASS' for x in ('result','checksum','patch','stage','check-plist','package')}
        self.proof.update(port_inputs=port_inputs(self.port),package_path=str(self.archive),package_sha256=sha(self.archive),stage_binary_sha256='a'*64)
        self.item=dict(archive=str(self.archive),sha256=sha(self.archive),build_report=str(self.report))
        self.save()
    def save(self):self.report.write_text(json.dumps(self.proof))
    def check(self):return verify_crio_build(self.item,self.port)
    def test_matching_report(self):self.assertEqual(self.check()['package_sha256'],sha(self.archive))
    def test_missing_report(self):
        del self.item['build_report']
        with self.assertRaisesRegex(ValueError,'requires a fresh'):self.check()
    def test_metadata_only_report(self):
        self.proof['result']='PACKAGE_METADATA_CORRECTED';self.save()
        with self.assertRaisesRegex(ValueError,'did not pass'):self.check()
    def test_changed_patch(self):
        (self.port/'files/patch-proc').write_text('new patch')
        with self.assertRaisesRegex(ValueError,'current port'):self.check()
    def test_changed_archive(self):
        self.archive.write_bytes(b'replaced package')
        with self.assertRaisesRegex(ValueError,'differs'):self.check()
    def test_missing_patch_phase(self):
        del self.proof['patch'];self.save()
        with self.assertRaisesRegex(ValueError,'did not pass patch'):self.check()
    def test_symlinked_report_rejected(self):
        target=self.root/'real-result.json';target.write_text(json.dumps(self.proof))
        self.report.unlink();self.report.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'report must not be a symlink'):self.check()
    def test_symlinked_archive_rejected(self):
        target=self.root/'real-fixture.pkg';target.write_bytes(self.archive.read_bytes())
        self.archive.unlink();self.archive.symlink_to(target)
        self.item['archive']=str(self.archive)
        with self.assertRaisesRegex(ValueError,'archive must not be a symlink'):self.check()

if __name__=='__main__':unittest.main()
