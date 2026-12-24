import hashlib,json,pathlib,subprocess,tempfile,unittest
from runtime_cleanup import WorkerVerifier

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name);self.binding={}
  for n in ('known_hosts','id_ed25519'):
   data=n.encode();(self.root/n).write_bytes(data);(self.root/n).chmod(0o600);self.binding[n]=hashlib.sha256(data).hexdigest()
  self.responses=[];self.calls=[]
 def tearDown(self):self.tmp.cleanup()
 def runner(self,cmd,**kwargs):
  self.calls.append((cmd,kwargs));out=self.responses.pop(0);return subprocess.CompletedProcess(cmd,0,out,'')
 def verifier(self):return WorkerVerifier(self.root/'known_hosts',self.root/'id_ed25519',self.binding,'worker-qualification-r3',{'pod_cidr':'10.245.1.0/24','ip':'10.245.1.6','uid':'owned','kind':'Pod','name':'probe','namespace':'test','token':'token','worker_node_ip':'172.30.56.3','worker_hostname':'worker-qualification-r3','worker_binding':self.binding},self.runner)
 def test_clean_checks_owned_sandbox_and_exact_lease(self):
  self.responses=['worker-qualification-r3\n','inet 172.30.56.3 netmask 0xffffff00\n',json.dumps({'items':[{'metadata':{'uid':'other'}}]}),'absent'];self.assertTrue(self.verifier()({'uid':'owned','kind':'Pod','name':'probe','namespace':'test','token':'token'}));self.assertIn('/var/run/cni/networks/matching-lab/10.245.1.6',self.calls[3][0][-1]);self.assertIn('UserKnownHostsFile=', ' '.join(self.calls[3][0]))
 def test_matching_sandbox_stops_before_lease(self):
  self.responses=['worker-qualification-r3\n','inet 172.30.56.3 netmask 0xffffff00\n',json.dumps({'items':[{'metadata':{'uid':'owned'}}]})];self.assertFalse(self.verifier()({'uid':'owned','kind':'Pod','name':'probe','namespace':'test','token':'token'}));self.assertEqual(len(self.calls),3)
 def test_lease_and_untrustworthy_listing_fail_closed(self):
  self.responses=['worker-qualification-r3\n','inet 172.30.56.3 netmask 0xffffff00\n','{"items":[]}','present'];self.assertFalse(self.verifier()({'uid':'owned','kind':'Pod','name':'probe','namespace':'test','token':'token'}))
  self.responses=['worker-qualification-r3\n','inet 172.30.56.3 netmask 0xffffff00\n','{"items":[{}]}'];
  with self.assertRaisesRegex(RuntimeError,'metadata'):self.verifier()({'uid':'owned','kind':'Pod','name':'probe','namespace':'test','token':'token'})
 def test_container_image_mismatch_refuses_runtime(self):
  uid='owned';sid='a'*64;cid='b'*64
  self.responses=['worker-qualification-r3\n','inet 172.30.56.3 netmask 0xffffff00\n',json.dumps({'items':[{'id':sid,'metadata':{'uid':uid}}]}),json.dumps({'status':{'id':sid,'metadata':{'uid':uid},'network':{'ip':'10.245.1.6'},'state':'SANDBOX_READY','runtimeHandler':''}}),json.dumps({'status':{'id':cid,'state':'CONTAINER_RUNNING','imageRef':'other'},'info':{'sandboxID':sid}})]
  with self.assertRaisesRegex(RuntimeError,'container image'):self.verifier().verify_runtime({'uid':uid},'',cid,'expected')
 def test_wrong_worker_never_queries_cri(self):
  self.responses=['other\n'];
  with self.assertRaisesRegex(RuntimeError,'identity'):self.verifier()({'uid':'owned','kind':'Pod','name':'probe','namespace':'test','token':'token'})
  self.assertEqual(len(self.calls),1)
if __name__=='__main__':unittest.main()
