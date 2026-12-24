#!/usr/bin/env python3.12
"""Acceptance regression: reject incomplete, skipped and misleading PF evidence."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

spec=importlib.util.spec_from_file_location('checker',Path(__file__).with_name('check-pf-qualification.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
H='a'*64
class Evidence(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='5bsd-pf-report-');self.addCleanup(self.tmp.cleanup)
        self.w=Path(self.tmp.name)
        for name in ('kernel','local-test','vnet-test'):(self.w/(name+'.sha256')).write_text(H+'\n')
        for name in ('test-exit-status','runner-exit-status'):(self.w/name).write_text('0\n')
        for name in ('rules','states','anchors','jails','interfaces'):
            for suffix in ('before','after'):(self.w/(name+'.'+suffix)).write_text({'jails':'jid\n','interfaces':'lo0 vtnet0\n'}.get(name,''))
        self.root=ET.Element('testsuite');ET.SubElement(self.root,'properties')
        for program,case in sorted(m.EXPECTED):ET.SubElement(self.root,'testcase',classname=program,name=case,time='0.1')
        self.save()
    def save(self):ET.ElementTree(self.root).write(self.w/'results.xml')
    def check(self):return m.validate(self.w,H,H,H)
    def test_complete(self):self.assertEqual(self.check()['result'],'PASS')
    def test_nonpassing(self):
        for kind in ('skipped','failure','error','unknown'):
            with self.subTest(kind=kind):
                item=ET.SubElement(self.root.find('testcase'),kind);self.save()
                with self.assertRaises(ValueError):self.check()
                self.root.find('testcase').remove(item)
    def test_expected_failure(self):
        ET.SubElement(self.root.find('testcase'),'system-err').text='Expected failure result details\nknown bug'
        self.save()
        with self.assertRaises(ValueError):self.check()
    def test_missing(self):
        self.root.remove(self.root.find('testcase'));self.save()
        with self.assertRaises(ValueError):self.check()
    def test_duplicate(self):
        first=self.root.find('testcase');ET.SubElement(self.root,'testcase',**first.attrib);self.save()
        with self.assertRaises(ValueError):self.check()
    def test_unexpected(self):
        self.root.find('testcase').set('name','not-requested');self.save()
        with self.assertRaises(ValueError):self.check()
    def test_cleanup(self):
        for name in ('rules','states','anchors','jails','interfaces'):
            with self.subTest(name=name):
                p=self.w/(name+'.after');old=p.read_bytes();p.write_text('leaked\n')
                with self.assertRaises(ValueError):self.check()
                p.write_bytes(old)
    def test_identity(self):
        for name in ('kernel','local-test','vnet-test'):
            with self.subTest(name=name):
                p=self.w/(name+'.sha256');p.write_text('b'*64+'\n')
                with self.assertRaises(ValueError):self.check()
                p.write_text(H+'\n')
    def test_failed_status(self):
        for name in ('test-exit-status','runner-exit-status'):
            with self.subTest(name=name):
                p=self.w/name;p.write_text('1\n')
                with self.assertRaises(ValueError):self.check()
                p.write_text('0\n')
    def test_incomplete_runner(self):
        (self.w/'runner-exit-status').unlink()
        with self.assertRaises(OSError):self.check()
    def test_malformed_xml(self):
        (self.w/'results.xml').write_text('<testsuite>')
        with self.assertRaises(ET.ParseError):self.check()
    def test_invalid_expected_hash(self):
        with self.assertRaises(ValueError):m.validate(self.w,'',H,H)
if __name__=='__main__':unittest.main()
