import base64,hashlib,importlib.util,json,subprocess,tempfile,unittest
from pathlib import Path
p=Path(__file__).with_name('cross-node-ssh-inventory-candidate.py');s=importlib.util.spec_from_file_location('ssh_inv',p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();root=Path(self.temp.name)
  for name in ('key','known','adapter'):(root/name).write_text(name)
  self.c={'user':'tester','address':'127.0.0.1','port':25431,'key':str(root/'key'),'known_hosts':str(root/'known'),'python':'/usr/bin/python3','sudo':True,'timeout':120,'adapter':str(root/'adapter'),'adapter_sha256':hashlib.sha256(b'adapter').hexdigest(),'guest_config':{'node':'test'}}
 def tearDown(self):self.temp.cleanup()
 def test_ssh_pins_known_host_key_and_no_forwarding(self):
  args,source=m.make_ssh(self.c)
  for value in ('StrictHostKeyChecking=yes','BatchMode=yes','IdentitiesOnly=yes','IdentityAgent=none','ClearAllForwardings=yes','GlobalKnownHostsFile=/dev/null','UserKnownHostsFile='+self.c['known_hosts']):self.assertIn(value,args)
  self.assertEqual(args[1:3],['-F','/dev/null']);self.assertIn('tester@127.0.0.1',args);self.assertEqual(source,b'adapter');self.assertIn('sudo -n',args[-1])
 def test_untrusted_paths_host_and_hash_refused(self):
  for key,value in [('address','example.com'),('python','/usr/bin/python3;touch'),('user','bad user'),('adapter_sha256','0'*64),('known_hosts','relative')]:
   c=dict(self.c);c[key]=value
   with self.assertRaises(RuntimeError):m.make_ssh(c)
 def test_remote_error_and_valid_stdout_not_pass(self):
  def runner(*a,**kw):return subprocess.CompletedProcess([],1,'{"result":"PASS"}','secret')
  with self.assertRaisesRegex(RuntimeError,'no receipt'):m.invoke(self.c,{'mode':'cleanup'},runner)
 def test_envelope_pins_code_and_request_without_shell_input(self):
  def runner(args,**kwargs):
   envelope=json.loads(kwargs['input']);self.assertEqual(base64.b64decode(envelope['adapter']),b'adapter');self.assertEqual(envelope['request']['mode'],'cleanup');self.assertNotIn('secret-value',args[-1]);return subprocess.CompletedProcess([],0,'{"node":"n"}','')
  self.assertEqual(m.invoke(self.c,{'mode':'cleanup','test':'secret-value'},runner),{'node':'n'})
 def test_remote_bootstrap_runs_adapter_in_memory(self):
  source=b'def validate_config(c): return c\ndef handle(r,c,run): return {"node":c["node"],"mode":r["mode"]}\n'
  envelope={'adapter':base64.b64encode(source).decode(),'guest_config':{'node':'n'},'request':{'mode':'cleanup'}}
  r=subprocess.run(['/usr/local/bin/python3.12','-c',m.REMOTE],input=json.dumps(envelope),text=True,capture_output=True)
  self.assertEqual(r.returncode,0);self.assertEqual(json.loads(r.stdout),{'node':'n','mode':'cleanup'})
 def test_reject_invalid_json_even_zero_exit(self):
  with self.assertRaises(ValueError):m.invoke(self.c,{'mode':'preflight'},lambda *a,**k:subprocess.CompletedProcess([],0,'not json',''))
if __name__=='__main__':unittest.main()
