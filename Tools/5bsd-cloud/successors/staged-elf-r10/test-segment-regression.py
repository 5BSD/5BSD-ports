import importlib.util,pathlib,struct,unittest
P=pathlib.Path(__file__).parent;s=importlib.util.spec_from_file_location('fixture',P/'test-layouts.py');M=importlib.util.module_from_spec(s);s.loader.exec_module(M)
class Independent(unittest.TestCase):
 def test_mapped_bytes_outside_sections_must_match(self):
  f=M.Layouts();f.setUp();self.addCleanup(f.doCleanups);debug,record,retain=f.setup_copy()
  for name,extra in (('/usr/sbin/capsule',b'GOOD'),('/sbin/capsule',b'EVIL')):
   p=f.f.root/name[1:];data=bytearray(p.read_bytes());phoff=struct.unpack_from('<Q',data,32)[0]
   # Add an executable PT_LOAD mapping with no corresponding allocated section.
   struct.pack_into('<H',data,56,2);offset=len(data)+56
   data.extend(struct.pack('<IIQQQQQQ',1,5,offset,8192,8192,4,4,1));data.extend(extra);p.write_bytes(data)
  record['sha256']=retain['/sbin/capsule']['sha256']=M.A.sha(f.f.root/'sbin/capsule');record['canonical_sha256']=M.A.sha(f.f.root/'usr/sbin/capsule')
  result=f.audit(retain=retain,copies={'/sbin/capsule':record})
  self.assertEqual(result['status'],'failed',result['errors'])
if __name__=='__main__':unittest.main()
