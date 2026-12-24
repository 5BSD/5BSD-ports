import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from importlib.util import spec_from_file_location, module_from_spec


def load(name, path):
    spec=spec_from_file_location(name,path);m=module_from_spec(spec);spec.loader.exec_module(m);return m

D=Path(__file__).parent
T=load('fixtures',D/'test-audit.py')
A=T.A
C=load('consumer',D/'check-staged-elf-payload.py')


class Consumer(unittest.TestCase):
    def setUp(self):
        self.fixture=T.TestAudit();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.stage=self.root/'worldstage'
        self.fixture.root.rename(self.stage)
        self.fixture.root=self.stage;self.fixture.meta=self.stage/'METALOG'
        self.report=self.root/'world-debug-audit.json';self.record()
    def record(self, unsplit=None):
        self.data=A.audit(self.stage,self.stage/'METALOG',T.C,'world',{},unsplit)
        self.assertEqual(self.data['status'],'passed',self.data['errors'])
        self.save()
    def save(self):self.report.write_text(json.dumps(self.data))
    def verify(self):return C.verify(self.root,[self.report],single_root=True)
    def test_full_success_no_elf_reverification(self):
        with patch.object(T.C,'verify',side_effect=AssertionError('ELF work repeated')):
            records,checked=self.verify()
        self.assertEqual(records[str(self.report)]['scope'],'single-root-inventory-and-provenance')
        self.assertIn(str(self.stage/'METALOG'),checked)
    def test_added_removed_changed_type(self):
        p=self.stage/'bin/a';original=p.read_bytes()
        for mutation in ('added','removed','content','type'):
            with self.subTest(mutation=mutation):
                if mutation=='added':(self.stage/'new').write_text('not ELF')
                elif mutation=='removed':p.unlink()
                elif mutation=='content':p.write_bytes(original+b'x')
                else:p.unlink();p.mkdir()
                with self.assertRaises(ValueError):self.verify()
                if (self.stage/'new').exists():(self.stage/'new').unlink()
                if p.is_dir():p.rmdir()
                p.write_bytes(original)
    def test_symlink_target(self):
        p=self.stage/'alias';p.symlink_to('bin/a');self.fixture.metadata();self.record()
        p.unlink();p.symlink_to('bin/missing')
        with self.assertRaisesRegex(ValueError,'inventory changed'):self.verify()
    def test_unsplit_payload_and_source(self):
        p=self.stage/'usr/lib/crti.o';p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(T.elf({'.symtab':b'symbol'},1))
        self.fixture.metadata();policy={'/usr/lib/crti.o':{'sha256':A.sha(p),'classification':'csu-link-input','reason':'review'}}
        self.record(policy);self.verify()
        p.write_bytes(p.read_bytes()+b'x')
        with self.assertRaises(ValueError):self.verify()
    def test_provenance_mutation(self):
        p=self.root/'rule';p.write_text('first');self.data['inputs_sha256'][str(p)]=A.sha(p);self.save();self.verify()
        p.write_text('second')
        with self.assertRaisesRegex(ValueError,'provenance changed'):self.verify()
    def test_policy_provenance(self):
        p=self.root/'policy';p.write_text('{}');self.data.update(retain_policy_path=str(p),retain_policy_sha256=A.sha(p));self.save();self.verify()
        p.write_text('changed')
        with self.assertRaises(ValueError):self.verify()
    def test_legacy_optin_and_unknown_schema(self):
        self.data['format']=1;self.save()
        with self.assertRaisesRegex(ValueError,'legacy'):self.verify()
        records,_=C.verify(self.root,[self.report],True)
        self.assertEqual(records[str(self.report)]['scope'],'legacy-pair-hashes-only')
        for version in (3,True,'2'):
            self.data['format']=version;self.save()
            with self.assertRaises(ValueError):C.verify(self.root,[self.report],True)
    def test_missing_classification_and_selective_root(self):
        self.data['unsplit']['/bin/a']={'sha256':A.sha(self.stage/'bin/a')};self.save()
        with self.assertRaises(ValueError):self.verify()
        self.data['unsplit']={};self.data['stage']=str(self.stage/'bin');self.save()
        with self.assertRaises(ValueError):self.verify()
    def test_debug_coverage_and_pair_identity(self):
        self.data['pairs']['/bin/a']['binary']=str(self.stage/'other');self.save()
        with self.assertRaises(ValueError):self.verify()

    def test_complete_stage_set(self):
        with self.assertRaisesRegex(ValueError,'exactly one world'):
            C.verify(self.root,[self.report])
        with self.assertRaisesRegex(ValueError,'duplicate canonical'):
            C.verify(self.root,[self.report,self.report])
        duplicate=self.root/'duplicate.json';duplicate.write_bytes(self.report.read_bytes())
        with self.assertRaisesRegex(ValueError,'duplicate audit kind'):
            C.verify(self.root,[self.report,duplicate])
        # Actual separate kernel root with genuine pair; checker kernel mode
        # needs retained loader symbols, so construct a fresh kernel fixture.
        import shutil
        kroot=self.root/'kernelstage/kernel';shutil.copytree(self.stage,kroot)
        meta=self.root/'kernelstage/kernel.meta'
        (kroot/'METALOG').rename(meta)
        data=A.audit(kroot,meta,T.C,'kernel',{})
        self.assertEqual(data['status'],'passed')
        kp=self.root/'kernel-debug-audit.json';kp.write_text(json.dumps(data))
        records,_=C.verify(self.root,[self.report,kp])
        self.assertEqual({r['kind'] for r in records.values()},{'world','kernel'})
        with self.assertRaisesRegex(ValueError,'exactly one world'):C.verify(self.root,[kp])
    def test_producer_role_required(self):
        for field in ('producer_path','producer_sha256'):
            original=self.data.pop(field);self.save()
            with self.assertRaisesRegex(ValueError,'producer/inventory'):self.verify()
            self.data[field]=original
    def test_checker_provenance_required(self):
        for field in ('checker_path','checker_sha256'):
            original=self.data.pop(field);self.save()
            with self.assertRaisesRegex(ValueError,'ELF checker provenance'):self.verify()
            self.data[field]=original
        self.data['inputs_sha256'].pop(T.C.__file__);self.save()
        with self.assertRaisesRegex(ValueError,'ELF checker provenance'):self.verify()

if __name__=='__main__':unittest.main()
