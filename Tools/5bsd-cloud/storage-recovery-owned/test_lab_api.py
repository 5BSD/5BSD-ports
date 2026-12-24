import hashlib, json, pathlib, subprocess, tempfile, unittest
from unittest.mock import patch
import lab_api

class Tests(unittest.TestCase):
 def setUp(self):
  self.dir=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.dir.name);self.binding={}
  for name in ('known_hosts','id_ed25519'):
   data=('fixture-'+name).encode();(self.root/name).write_bytes(data);(self.root/name).chmod(0o600);self.binding[name]=hashlib.sha256(data).hexdigest()
 def tearDown(self):self.dir.cleanup()
 def test_identity_checked_before_mutation_and_transport_isolated(self):
  calls=[]
  def run(cmd,**kwargs):
   calls.append((cmd,kwargs));return subprocess.CompletedProcess(cmd,0,json.dumps({'metadata':{'uid':'expected'}} if len(calls)==1 else {'kind':'Pod'}),'')
  api=lab_api.API(self.root,'expected',run,self.binding);api.create({'kind':'Pod','metadata':{'namespace':'test'}})
  self.assertEqual(len(calls),2);self.assertIn('get --raw /api/v1/namespaces/kube-system',calls[0][0][-1]);self.assertIn('create --raw /api/v1/namespaces/test/pods -f -',calls[1][0][-1])
  for flag in ['-F','IdentitiesOnly=yes','ForwardAgent=no','ClearAllForwardings=yes','GlobalKnownHostsFile=/dev/null','StrictHostKeyChecking=yes']:self.assertIn(flag,calls[1][0])
 def test_identity_failure_and_path_injection_block_mutation(self):
  calls=[]
  def run(cmd,**kwargs):calls.append(cmd);return subprocess.CompletedProcess(cmd,0,'{"metadata":{"uid":"other"}}','')
  api=lab_api.API(self.root,'expected',run,self.binding)
  with self.assertRaisesRegex(RuntimeError,'identity mismatch'):api.create({'kind':'Pod','metadata':{'namespace':'test'}})
  self.assertEqual(len(calls),1)
  with self.assertRaises(ValueError):api.path('Pod','test','../other')
 def test_changed_key_fails_before_api(self):
  calls=[]
  api=lab_api.API(self.root,'expected',lambda *a,**k:calls.append(a),self.binding)
  (self.root/'id_ed25519').write_text('changed')
  with self.assertRaisesRegex(RuntimeError,'digest changed'):api.authenticate()
  self.assertFalse(calls)
 def test_path_replacement_does_not_replace_held_inode(self):
  def run(cmd,**kwargs):
   copy=pathlib.Path(cmd[cmd.index('-i')+1]);(self.root/'replacement').write_text('different');(self.root/'replacement').chmod(0o600);(self.root/'replacement').replace(self.root/'id_ed25519')
   self.assertEqual(copy.read_bytes(),b'fixture-id_ed25519')
   return subprocess.CompletedProcess(cmd,0,'{}','')
  api=lab_api.API(self.root,'expected',run,self.binding);self.assertEqual(api.request('get','/path'),{})
  with self.assertRaisesRegex(RuntimeError,'digest changed'):api.request('get','/path')
 def test_in_place_credential_mutation_fences_outcome(self):
  def run(cmd,**kwargs):
   pathlib.Path(cmd[cmd.index('-i')+1]).write_text('changed')
   return subprocess.CompletedProcess(cmd,0,'{}','')
  api=lab_api.API(self.root,'expected',run,self.binding)
  with self.assertRaisesRegex(RuntimeError,'outcome ambiguous'):api.request('get','/path')
 def test_journal_exclusive_and_synced(self):
  with tempfile.TemporaryDirectory() as d:
   path=pathlib.Path(d)/'intent';j=lab_api.Journal(path);j.append({'state':'creating'});j.close()
   self.assertEqual(json.loads(path.read_text()),{'state':'creating'})
   with self.assertRaises(FileExistsError):lab_api.Journal(path)
 def test_second_process_cannot_resume_locked_journal(self):
  with tempfile.TemporaryDirectory() as d:
   path=pathlib.Path(d)/'intent';j=lab_api.Journal(path);j.append({'state':'header'})
   cmd=['python3.12','-c','import lab_api,sys; lab_api.Journal(sys.argv[1],resume=True)',str(path)]
   result=subprocess.run(cmd,cwd=pathlib.Path(__file__).parent,capture_output=True,text=True,timeout=10)
   self.assertNotEqual(result.returncode,0);self.assertIn('BlockingIOError',result.stderr);j.close()
   j=lab_api.Journal(path,resume=True);self.assertEqual(j.records(),[{'state':'header'}]);j.close()
 def test_journal_failure_fences_future_writes(self):
  with tempfile.TemporaryDirectory() as d:
   j=lab_api.Journal(pathlib.Path(d)/'intent')
   with patch('lab_api.os.fsync',side_effect=OSError('fault')):
    with self.assertRaises(OSError):j.append({'state':'creating'})
   with self.assertRaisesRegex(RuntimeError,'fenced'):j.append({'state':'created'})
   j.close()
if __name__=='__main__':unittest.main()
