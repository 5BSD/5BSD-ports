import hashlib,json,pathlib,subprocess,tempfile,unittest
import lab_api,ownership,storage_lifecycle,runtime_cleanup
from test_ownership import API

class Fake(API):
 def __init__(self):super().__init__();self.expected_uid='cluster';self.binding={'known_hosts':'one','id_ed25519':'two'};self.nodeuid='node-uid'
 def get_node(self,name):return {'metadata':{'name':name,'uid':self.nodeuid},'spec':{'podCIDR':'10.245.1.0/24'},'status':{'addresses':[{'type':'InternalIP','address':'172.30.56.3'}]}}
 def delete(self,kind,ns,name,opts):
  self.deletes.append((kind,ns,name,opts));key=(kind,ns,name)
  if self.objects[key]['metadata']['uid']!=opts['preconditions']['uid']:raise RuntimeError('UID conflict')
  del self.objects[key]
 def get_optional(self,*key):return self.objects.get(key)

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name);self.path=self.root/'journal';self.api=Fake();self.binding={}
  for n in ('known_hosts','id_ed25519'):
   data=n.encode();p=self.root/n;p.write_bytes(data);p.chmod(0o600);self.binding[n]=hashlib.sha256(data).hexdigest()
 def tearDown(self):self.tmp.cleanup()
 def make(self):
  j=lab_api.Journal(self.path);run=storage_lifecycle.FixtureRun(self.api,j);item=run.start([{'kind':'Pod','metadata':{'name':'fixture','namespace':'test'},'spec':{'nodeName':'node1'},'status':{'podIP':'10.245.1.6'}}])[0];return j,run,item
 def capture(self,j,item):return ownership.capture_pod_evidence(j,self.api,item,'node1','node-uid','10.245.1.0/24','172.30.56.3','worker',self.binding,self.verifier)
 def verifier(self,evidence,lease='absent'):
  def runner(cmd,**kwargs):
   command=cmd[-1]
   output='worker\n' if 'hostname' in command else ('inet 172.30.56.3 netmask 0xffffff00\n' if 'ifconfig' in command else (json.dumps({'items':[]}) if 'crictl' in command else lease))
   return subprocess.CompletedProcess(cmd,0,output,'')
  return runtime_cleanup.WorkerVerifier(self.root/'known_hosts',self.root/'id_ed25519',self.binding,'worker',evidence,runner)
 def test_complete_resume_owned_pod_and_cleanup(self):
  j,run,item=self.make();e=self.capture(j,item);j.close();j=lab_api.Journal(self.path,resume=True);run=storage_lifecycle.FixtureRun(self.api,j);self.assertEqual(run.restore(),[item]);run.remove_and_verify(item,self.verifier(e));self.assertEqual(ownership.resume(j,'cluster',self.api),[]);j.close()
 def test_restart_after_delete_acceptance_can_verify_cleanup(self):
  j,run,item=self.make();e=self.capture(j,item);ownership.cleanup(j,self.api,item);j.close();j=lab_api.Journal(self.path,resume=True);ownership.verify_cleanup(j,self.api,item,self.verifier(e));self.assertEqual(ownership.resume(j,'cluster',self.api),[]);j.close()
 def test_runtime_leak_cannot_be_called_success(self):
  j,run,item=self.make();e=self.capture(j,item)
  with self.assertRaisesRegex(ownership.OwnershipError,'not verified'):run.remove_and_verify(item,self.verifier(e,'present'),timeout=0)
  with self.assertRaisesRegex(ownership.OwnershipError,'accepted deletion'):ownership.resume(j,'cluster',self.api)
  j.close()
 def test_missing_evidence_refuses_before_delete(self):
  j,run,item=self.make()
  with self.assertRaisesRegex(ownership.OwnershipError,'evidence'):run.remove_and_verify(item,None)
  self.assertFalse(self.api.deletes);j.close()
 def test_node_replacement_refuses_before_delete(self):
  j,run,item=self.make();e=self.capture(j,item);self.api.nodeuid='replacement'
  with self.assertRaisesRegex(ownership.OwnershipError,'evidence changed'):run.remove_and_verify(item,self.verifier(e))
  self.assertFalse(self.api.deletes);j.close()
 def test_mismatched_verifier_refuses_cleanup_claim(self):
  j,run,item=self.make();e=self.capture(j,item);other=dict(e,ip='10.245.1.7')
  with self.assertRaisesRegex(ownership.OwnershipError,'does not match'):run.remove_and_verify(item,self.verifier(other))
  self.assertFalse(self.api.deletes);j.close()
 def test_wrong_worker_host_ip_prevents_delete(self):
  j,run,item=self.make();e=self.capture(j,item)
  def runner(cmd,**kwargs):
   out='worker\n' if 'hostname' in cmd[-1] else 'inet 172.30.56.99 netmask 0xffffff00\n'
   return subprocess.CompletedProcess(cmd,0,out,'')
  verifier=runtime_cleanup.WorkerVerifier(self.root/'known_hosts',self.root/'id_ed25519',self.binding,'worker',e,runner)
  with self.assertRaisesRegex(RuntimeError,'node IP mismatch'):run.remove_and_verify(item,verifier)
  self.assertFalse(self.api.deletes);j.close()
 def test_wrong_worker_credentials_rejected(self):
  j,run,item=self.make();e=self.capture(j,item)
  with self.assertRaisesRegex(ValueError,'binding mismatch'):runtime_cleanup.WorkerVerifier(self.root/'known_hosts',self.root/'id_ed25519',{'known_hosts':'wrong','id_ed25519':'wrong'},'worker',e)
  self.assertFalse(self.api.deletes);j.close()
 def test_wrong_kubernetes_internal_ip_rejects_evidence(self):
  j,run,item=self.make();self.api.get_node=lambda name:{'metadata':{'name':name,'uid':'node-uid'},'spec':{'podCIDR':'10.245.1.0/24'},'status':{'addresses':[{'type':'InternalIP','address':'172.30.56.99'}]}}
  with self.assertRaisesRegex(ownership.OwnershipError,'InternalIP mismatch'):self.capture(j,item)
  self.assertFalse(self.api.deletes);j.close()
 def test_api_bound_pod_ip_and_node_identity(self):
  j,run,item=self.make();e=self.capture(j,item);self.assertEqual(e['ip'],'10.245.1.6');self.assertEqual(ownership.resume(j,'cluster',self.api),[item]);self.api.nodeuid='replacement'
  with self.assertRaisesRegex(ownership.OwnershipError,'node identity'):self.capture(j,item)
  j.close()
if __name__=='__main__':unittest.main()
