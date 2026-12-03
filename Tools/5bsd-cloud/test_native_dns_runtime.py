import copy, hashlib, importlib.util, json, os, tempfile, unittest
from pathlib import Path
import native_dns_runtime as n
P=Path(__file__).resolve().with_name('cross-node-guest-inventory-candidate.py')
s=importlib.util.spec_from_file_location('inventory',P);inventory=importlib.util.module_from_spec(s);s.loader.exec_module(inventory)

class Tests(unittest.TestCase):
 def setUp(self):
  self.uid='pod-uid';self.sid='sandbox';self.cid='container';self.ip='10.244.1.2';self.image='sha256:'+'a'*64;self.digest='b'*64
  self.pods={'items':[{'id':self.sid,'metadata':{'uid':self.uid}}]}
  self.sandbox={'status':{'id':self.sid,'metadata':{'uid':self.uid},'network':{'ip':self.ip},'state':'SANDBOX_READY','runtimeHandler':''}}
  self.listing={'containers':[{'id':self.cid}]}
  self.container={'status':{'id':self.cid,'metadata':{'name':'coredns'},'state':'CONTAINER_RUNNING','imageId':self.image},'info':{'sandboxID':self.sid,'runtimeSpec':{'root':{'path':'/var/tmp/root'}}}}
 def runner(self,cmd):
  if 'pods' in cmd:return json.dumps(self.pods)
  if 'inspectp' in cmd:return json.dumps(self.sandbox)
  if 'ps' in cmd:return json.dumps(self.listing)
  if 'inspect' in cmd:return json.dumps(self.container)
  raise AssertionError(cmd)
 def run_inspection(self):return n.inspect_runtime(self.runner,[],inventory,self.uid,self.ip,self.image,self.digest,measure=lambda root:self.digest)
 def test_observes_owned_container_and_limits_scope(self):
  r=self.run_inspection();self.assertEqual(r['binary_sha256'],self.digest);self.assertIn('not measured',r['binary_scope']);self.assertIn('not measured',r['handler_scope'])
 def test_fails_closed_on_wrong_sandbox_container_or_image(self):
  for mutate in ('uid','ip','handler','sandbox','image','duplicate'):
   with self.subTest(mutate=mutate):
    self.setUp()
    if mutate=='uid':self.sandbox['status']['metadata']['uid']='wrong'
    if mutate=='ip':self.sandbox['status']['network']['ip']='10.0.0.4'
    if mutate=='handler':self.sandbox['status']['runtimeHandler']='other'
    if mutate=='sandbox':self.container['info']['sandboxID']='other'
    if mutate=='image':self.container['status']['imageId']='sha256:'+'c'*64
    if mutate=='duplicate':self.listing['containers'].append({'id':self.cid})
    with self.assertRaises(RuntimeError):self.run_inspection()
 def test_retained_sanitized_crio_container_shape(self):
  f=P.parent/'fixtures'/'cri-container-sanitized.json'
  self.container=json.loads(f.read_text())
  self.cid=self.container['status']['id'];self.sid=self.container['info']['sandboxID']
  self.image=self.container['status']['imageId'];self.container['status']['metadata']['name']='coredns'
  self.pods['items'][0]['id']=self.sid;self.sandbox['status']['id']=self.sid;self.listing['containers'][0]['id']=self.cid
  result=self.run_inspection();self.assertEqual(result['container']['id'],self.cid)
  del self.container['info']['runtimeSpec']['root']['path']
  with self.assertRaisesRegex(RuntimeError,'root'):self.run_inspection()
 def test_fails_if_observed_identity_changes(self):
  calls=0
  def run(cmd):
   nonlocal calls
   result=self.runner(cmd)
   if 'inspect' in cmd:
    calls+=1
    if calls==2:
     d=json.loads(result);d['status']['imageId']='sha256:'+'c'*64;return json.dumps(d)
   return result
  with self.assertRaises(RuntimeError):n.inspect_runtime(run,[],inventory,self.uid,self.ip,self.image,self.digest,measure=lambda root:self.digest)
 def test_real_filesystem_hash_and_symlinks(self):
  with self.assertRaisesRegex(RuntimeError,'not canonical'):n.hash_container_binary('/')
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);(root/'usr/local/bin').mkdir(parents=True);binary=root/'usr/local/bin/coredns';binary.write_bytes(b'qualified')
   self.assertEqual(n.hash_container_binary(str(root)),hashlib.sha256(b'qualified').hexdigest())
   binary.unlink();binary.symlink_to('/etc/passwd')
   with self.assertRaises(OSError):n.hash_container_binary(str(root))
   binary.unlink();(root/'usr/local/bin').rename(root/'usr/local/actual');(root/'usr/local/bin').symlink_to('actual')
   with self.assertRaises(OSError):n.hash_container_binary(str(root))
if __name__=='__main__':unittest.main()
