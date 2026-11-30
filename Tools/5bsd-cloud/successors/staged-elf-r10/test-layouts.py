import json,os,struct,tempfile,unittest,zlib
from pathlib import Path
from unittest.mock import patch
from importlib.util import spec_from_file_location,module_from_spec
D=Path(__file__).parent
def load(n,p):
 s=spec_from_file_location(n,p);m=module_from_spec(s);s.loader.exec_module(m);return m
T=load('layout_fixtures',D/'test-audit.py');A=T.A;C=load('layout_consumer',D/'check-staged-elf-payload.py')
def capsule(debug,symbols,code=b'CODE'):
 link=b'capsule.debug\0';link+=b'\0'*(-len(link)%4)+struct.pack('<I',zlib.crc32(debug))
 data=bytearray(T.elf({'.text':code,'.gnu_debuglink':link,**({'.symtab':b'symbol'} if symbols else {'.xxxxxx':b'symbol'})},3))
 shoff=struct.unpack_from('<Q',data,40)[0];textoff=struct.unpack_from('<Q',data,shoff+2*64+24)[0]
 struct.pack_into('<I',data,shoff+64+4,3)
 struct.pack_into('<Q',data,shoff+2*64+8,6)
 phoff=len(data);struct.pack_into('<Q',data,32,phoff);struct.pack_into('<HH',data,54,56,1)
 data.extend(struct.pack('<IIQQQQQQ',1,5,textoff,4096,4096,len(code),len(code),4096));return bytes(data)
class Layouts(unittest.TestCase):
 def setUp(self):
  self.f=T.TestAudit();self.f.setUp();self.addCleanup(self.f.doCleanups)
 def install(self,name,data):
  p=self.f.root/name[1:];p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);return p
 def unsplit(self,name,rule):
  parts={'.symtab':b'sym'} if rule['symbols'] else {}
  if rule['classification']=='dtrace-link-input':parts['.debug_info']=b'dwarf'
  data=(T.elf32(parts,rule['elf_type'],rule.get('machine',3)) if rule.get('elf_class',2)==1 else T.elf(parts,rule['elf_type']))
  p=self.install(name,data);record={'classification':rule['classification'],'sha256':A.sha(p),'reason':'reviewed exact installation'}
  if rule['classification']=='googletest-no-debug-default':record['build_program']=Path(name).name
  return record
 def proof(self):
  helper=load('gtest_fixture',D/'test-gtest-evidence.py')
  return helper.fixture_proof(self.f.root.parent/'evidence',self.f.root,[Path(n).name for n,r in A.UNSPLIT_CATALOG.items() if r['classification']=='googletest-no-debug-default'])
 def audit(self,unsplit=None,retain=None,copies=None):
  self.f.metadata();return A.audit(self.f.root,self.f.meta,T.C,'world',retain or {},unsplit,copies=copies,gtest_proof=self.proof())
 def test_complete_exact_extra_catalog(self):
  policies={n:self.unsplit(n,r) for n,r in A.UNSPLIT_CATALOG.items()}
  r=self.audit(policies);self.assertEqual(r['status'],'passed',r['errors']);self.assertEqual(len(r['unsplit']),201)
 def test_complete_historical_layout_shapes_and_consumer(self):
  aliases={}
  for name,(canonical,source) in A.ALIAS_CATALOG.items():
   if not (self.f.root/canonical[1:]).exists():self.f.pair(canonical)
   p=self.f.root/name[1:];p.parent.mkdir(parents=True,exist_ok=True);os.link(self.f.root/canonical[1:],p)
   aliases[name]={'canonical':canonical,'sha256':A.sha(p),'reason':'exact reviewed alias'}
  policies={n:self.unsplit(n,r) for n,r in A.UNSPLIT_CATALOG.items()}
  for name in A.CSU_OBJECTS:
   path='/usr/lib/'+name;p=self.install(path,T.elf({'.symtab':b'symbol'},1));policies[path]={'classification':'csu-link-input','sha256':A.sha(p),'reason':'CSU source contract'}
  debug,copy,retain=self.setup_copy()
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name);self.f.root.rename(root/'worldstage');self.f.root=root/'worldstage';self.f.meta=self.f.root/'METALOG';self.f.metadata()
  r=A.audit(self.f.root,self.f.meta,T.C,'world',retain,policies,aliases=aliases,copies={'/sbin/capsule':copy},gtest_proof=self.proof())
  self.assertEqual(r['status'],'passed',r['errors']);self.assertEqual(len(r['aliases'])+len(r['unsplit'])+len(r['copies']),361)
  report=root/'audit.json';report.write_text(json.dumps(r));C.verify(root,[report],single_root=True)
 def test_unsplit_missing_policy_wrong_hash_type_source_and_new_name(self):
  name='/usr/tests/usr.sbin/BSDExtension/rltest_a.ko';rule=A.UNSPLIT_CATALOG[name];record=self.unsplit(name,rule)
  self.assertEqual(self.audit()['status'],'failed')
  for field,value in [('sha256','0'*64),('classification','generic-elf')]:
   bad=dict(record);bad[field]=value;self.assertEqual(self.audit({name:bad})['status'],'failed')
  self.install(name,T.elf({'.symtab':b'sym'},2));record['sha256']=A.sha(self.f.root/name[1:]);self.assertEqual(self.audit({name:record})['status'],'failed')
  record=self.unsplit(name,rule)
  source=next(iter(rule['sources']))
  with patch.dict(rule['sources'],{source:'0'*64}):self.assertEqual(self.audit({name:record})['status'],'failed')
  self.install('/usr/tests/usr.sbin/BSDExtension/unreviewed.ko',T.elf({'.symtab':b'sym'},1));self.assertEqual(self.audit({name:record})['status'],'failed')
 def test_googletest_requires_actual_build_and_stage_proof(self):
  name=next(n for n,r in A.UNSPLIT_CATALOG.items() if r['classification']=='googletest-no-debug-default')
  record=self.unsplit(name,A.UNSPLIT_CATALOG[name]);self.f.metadata()
  with self.assertRaisesRegex(ValueError,'pinned compiler evidence'):
   A.audit(self.f.root,self.f.meta,T.C,'world',{}, {name:record})
 def test_default_configuration_and_no_debug_not_inferred(self):
  name=next(n for n,r in A.UNSPLIT_CATALOG.items() if r['classification']=='googletest-no-debug-default');record=self.unsplit(name,A.UNSPLIT_CATALOG[name])
  for value in [False,None,'-g']:
   bad=dict(record);bad['debug_flags']=value;self.assertEqual(self.audit({name:bad})['status'],'failed')
  self.install(name,T.elf({'.debug_info':b'DWARF'},3));record['sha256']=A.sha(self.f.root/name[1:]);self.assertEqual(self.audit({name:record})['status'],'failed')
 def setup_copy(self):
  debug=T.elf({'.debug_info':b'dwarf'},3);self.install('/usr/lib/debug/usr/sbin/capsule.debug',debug)
  old=self.install('/usr/sbin/capsule',capsule(debug,False));new=self.install('/sbin/capsule',capsule(debug,True))
  record={'canonical':'/usr/sbin/capsule','sha256':A.sha(new),'canonical_sha256':A.sha(old),'reason':'reviewed second copy'}
  retain={'/sbin/capsule':{'sha256':A.sha(new),'reason':'filegroup copy retains symbols'}}
  return debug,record,retain
 def test_copied_capsule_real_checker_and_allocated_identity(self):
  debug,record,retain=self.setup_copy();r=self.audit(retain=retain,copies={'/sbin/capsule':record});self.assertEqual(r['status'],'passed',r['errors'])
  self.assertEqual(r['pairs']['/sbin/capsule']['declared_debug'],'/usr/lib/debug/usr/sbin/capsule.debug')
  p=self.install('/sbin/capsule',capsule(debug,True,b'EVIL'));record['sha256']=retain['/sbin/capsule']['sha256']=A.sha(p)
  r=self.audit(retain=retain,copies={'/sbin/capsule':record});self.assertTrue(any('allocated/program identity differs' in e for e in r['errors']),r['errors'])
 def test_copy_no_implicit_retained_or_partner_policy(self):
  debug,record,retain=self.setup_copy()
  self.assertEqual(self.audit(copies={'/sbin/capsule':record})['status'],'failed')
  bad=dict(record);bad['canonical']='/bin/a';self.assertEqual(self.audit(retain=retain,copies={'/sbin/capsule':bad})['status'],'failed')
  p=self.f.root/'usr/lib/debug/usr/sbin/capsule.debug';p.write_bytes(debug+b'x');r=self.audit(retain=retain,copies={'/sbin/capsule':record});self.assertTrue(any('CRC differs' in e for e in r['errors']))
 def test_consumer_extra_and_copy_revalidation(self):
  debug,record,retain=self.setup_copy();name='/usr/lib/dtrace/drti.o';policy={name:self.unsplit(name,A.UNSPLIT_CATALOG[name])}
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name);self.f.root.rename(root/'worldstage');self.f.root=root/'worldstage';self.f.meta=self.f.root/'METALOG';r=self.audit(policy,retain,{'/sbin/capsule':record});self.assertEqual(r['status'],'passed',r['errors']);report=root/'audit.json';report.write_text(json.dumps(r));C.verify(root,[report],single_root=True)
  for group in ['unsplit','copies']:
   bad=json.loads(json.dumps(r));entry=next(iter(bad[group].values()));entry['source_sha256']={};report.write_text(json.dumps(bad))
   with self.assertRaises(ValueError):C.verify(root,[report],single_root=True)
if __name__=='__main__':unittest.main()
