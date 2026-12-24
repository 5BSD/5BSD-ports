import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from importlib.util import spec_from_file_location,module_from_spec
D=Path(__file__).parent
def load(n,p):
 s=spec_from_file_location(n,p);m=module_from_spec(s);s.loader.exec_module(m);return m
T=load('fixture_alias',D/'test-audit.py');A=T.A;C=load('consumer_alias',D/'check-staged-elf-payload.py')
class Aliases(unittest.TestCase):
 def setUp(self):
  self.f=T.TestAudit();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.f.pair('/bin/test');self.alias=self.f.root/'bin/[';os.link(self.f.root/'bin/test',self.alias);self.f.metadata()
  self.policy={'/bin/[':{'canonical':'/bin/test','sha256':A.sha(self.alias),'reason':'explicit source-reviewed test alias'}}
 def audit(self,**kw):return A.audit(self.f.root,self.f.meta,T.C,'world',kw.pop('retain',{}),aliases=self.policy,**kw)
 def failed(self,result,text):
  self.assertEqual(result['status'],'failed');self.assertTrue(any(text in e for e in result['errors']),result['errors'])
 def test_real_checker_canonical_companion(self):
  r=self.audit();self.assertEqual(r['status'],'passed',r['errors']);self.assertEqual(r['pairs']['/bin/[']['declared_debug'],'/usr/lib/debug/bin/test.debug');self.assertEqual(r['aliases']['/bin/[']['inode'],self.alias.stat().st_ino)
 def test_all_four_catalog_entries(self):
  for alias,(canonical,source) in A.ALIAS_CATALOG.items():
   if alias=='/bin/[':continue
   self.f.pair(canonical);p=self.f.root/alias[1:];p.parent.mkdir(parents=True,exist_ok=True);os.link(self.f.root/canonical[1:],p)
   self.policy[alias]={'canonical':canonical,'sha256':A.sha(p),'reason':'reviewed explicit catalog'}
  self.f.metadata();r=self.audit();self.assertEqual(r['status'],'passed',r['errors']);self.assertEqual(len(r['aliases']),149)
 def test_canonical_metadata_omission_and_mid_audit_relink(self):
  self.f.meta.write_text('\n'.join(line for line in self.f.meta.read_text().splitlines() if not line.startswith('./bin/test '))+'\n')
  self.failed(self.audit(),'absent from metadata');self.f.metadata()
  original=T.C.verify
  def changed(*args,**kwargs):
   result=original(*args,**kwargs)
   if args[0]==self.alias:
    data=self.alias.read_bytes();self.alias.unlink();self.alias.write_bytes(data)
   return result
  with patch.object(T.C,'verify',side_effect=changed):self.failed(self.audit(),'same regular inode')
 def test_source_pin_changed(self):
  with patch.dict(A.ALIAS_SOURCES,{'bin/test/Makefile':'0'*64}):self.failed(self.audit(),'installation source changed')
 def test_copy_is_not_hardlink(self):
  data=self.alias.read_bytes();self.alias.unlink();self.alias.write_bytes(data);self.f.metadata();self.failed(self.audit(),'same regular inode')
 def test_symlink_is_not_alias(self):
  self.alias.unlink();self.alias.symlink_to('test');self.f.metadata();self.failed(self.audit(),'unused alias policy')
 def test_wrong_canonical_hash_reason_or_unknown_catalog(self):
  for field,value in [('canonical','/bin/a'),('canonical','/../../bin/test'),('sha256','0'*64),('reason','')]:
   with self.subTest(field=field,value=value):
    old=self.policy['/bin/['][field];self.policy['/bin/['][field]=value;self.failed(self.audit(),'policy mismatch');self.policy['/bin/['][field]=old
  self.policy['/bin/unknown']=self.policy['/bin/['];self.failed(self.audit(),'unused alias policy')
 def test_missing_canonical_companion_and_corruption(self):
  p=self.f.root/'usr/lib/debug/bin/test.debug';data=p.read_bytes();p.unlink();self.f.metadata();self.failed(self.audit(),'missing declared debug')
  p.write_bytes(data+b'x');self.f.metadata();self.failed(self.audit(),'CRC differs')
 def test_retained_policy_not_inherited(self):
  self.alias.unlink();self.f.pair('/bin/test',True);os.link(self.f.root/'bin/test',self.alias);self.f.metadata();self.policy['/bin/[']['sha256']=A.sha(self.alias)
  retain={'/bin/test':{'sha256':A.sha(self.alias),'reason':'canonical only'}}
  self.assertEqual(self.audit(retain=retain)['status'],'failed')
  retain['/bin/[']=dict(retain['/bin/test']);self.assertEqual(self.audit(retain=retain)['status'],'passed')
 def test_unnecessary_and_orphan_debug(self):
  p=self.f.root/'usr/lib/debug/bin/[.debug';p.write_bytes((self.f.root/'usr/lib/debug/bin/test.debug').read_bytes());self.f.metadata();self.failed(self.audit(),'unnecessary')
 def test_consumer_rechecks_alias_identity_and_source(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name);stage=root/'worldstage';self.f.root.rename(stage);self.f.root=stage;self.f.meta=stage/'METALOG';self.alias=stage/'bin/['
  report=root/'audit.json';r=self.audit();report.write_text(json.dumps(r));C.verify(root,[report],single_root=True)
  # Same bytes and metadata, severed hardlink: ordinary hash inventory remains equal.
  data=self.alias.read_bytes();self.alias.unlink();self.alias.write_bytes(data)
  with self.assertRaisesRegex(ValueError,'same regular inode'):C.verify(root,[report],single_root=True)
  self.alias.unlink();os.link(stage/'bin/test',self.alias);r=self.audit();r['aliases']['/bin/[']['source_sha256']={};report.write_text(json.dumps(r))
  with self.assertRaisesRegex(ValueError,'alias identity/source changed'):C.verify(root,[report],single_root=True)
 def test_external_policy_exact_record_binding(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name);self.f.root.rename(root/'worldstage');self.f.root=root/'worldstage';self.f.meta=self.f.root/'METALOG'
  policy=root/'aliases.json';policy.write_text(json.dumps(self.policy));r=self.audit();r.update(alias_policy_path=str(policy),alias_policy_sha256=A.sha(policy));report=root/'audit.json';report.write_text(json.dumps(r));C.verify(root,[report],single_root=True)
  policy.write_text('{}');r['alias_policy_sha256']=A.sha(policy);report.write_text(json.dumps(r))
  with self.assertRaisesRegex(ValueError,'external alias policy differs'):C.verify(root,[report],single_root=True)
 def test_consumer_forged_relation_or_missing_classification(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name);self.f.root.rename(root/'worldstage');self.f.root=root/'worldstage';self.f.meta=self.f.root/'METALOG';report=root/'audit.json'
  for change in ['map','declared','coverage']:
   with self.subTest(change=change):
    r=json.loads(json.dumps(self.audit()))
    if change=='map':r['alias_policy']['/bin/[']['canonical']='/bin/a'
    elif change=='declared':r['pairs']['/bin/[']['declared_debug']='/usr/lib/debug/bin/a.debug'
    else:r['aliases']={}
    report.write_text(json.dumps(r))
    with self.assertRaises(ValueError):C.verify(root,[report],single_root=True)
if __name__=='__main__':unittest.main()
