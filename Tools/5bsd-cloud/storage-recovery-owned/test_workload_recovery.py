import pathlib,tempfile,unittest
import lab_api,storage_workload
from test_lifecycle import Fake

class API(Fake):
 def exec_probe(self,ns,name,args):return 'retained-0'
 def get_runtime_class(self,name):return {'metadata':{'name':name,'uid':'runtime-uid'},'handler':'linux'}
class Verifier:
 def verify_runtime(self,item,handler,container_id,image_ref):return 'a'*64

class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.api=API();self.journal=lab_api.Journal(pathlib.Path(self.temp.name)/'journal');self.times=iter(range(1000));self.work=storage_workload.Workload(self.api,self.journal,'node1','node-uid','10.245.1.0/24','172.30.56.3','worker',{},None,{'fixture':{'class':'linux','handler':'linux'}},clock=self.times.__next__,sleep=lambda _:None)
  old='cri-o://'+'b'*64
  obj={'kind':'Pod','metadata':{'name':'fixture','namespace':'test'},'spec':{'runtimeClassName':'linux','nodeName':'node1','containers':[{'image':'probe@sha256:'+'a'*64,'imagePullPolicy':'Never','securityContext':{'runAsUser':1000,'runAsGroup':1000,'runAsNonRoot':True}}]},'status':{'conditions':[{'type':'Ready','status':'True'}],'containerStatuses':[{'containerID':old,'restartCount':0}]}}
  self.item=self.work.fixture.start([obj])[0];self.work.expected_pods={'fixture':{'image':'probe@sha256:'+'a'*64,'uid':1000,'gid':1000}};self.old=old;self.intent={'state':'workload-stop-intent','uid':self.item['uid'],'old_container_id':old,'value':'retained-0','runtime':{'class':'linux','class_uid':'runtime-uid','handler':'linux','sandbox_id':'a'*64}};self.journal.append(self.intent)
 def tearDown(self):self.journal.close();self.temp.cleanup()
 def test_ambiguous_unobserved_stop_is_never_retried(self):
  with self.assertRaisesRegex(RuntimeError,'deadline'):self.work.recover_stop(self.item,{},Verifier())
  self.assertEqual(len(self.journal.records()),4)
 def test_restart_after_crash_verifies_and_commits_once(self):
  pod=self.api.objects[('Pod','test','fixture')];pod['status']['containerStatuses']=[{'containerID':'cri-o://'+'c'*64,'restartCount':1,'lastState':{'terminated':{'containerID':self.old}}}]
  self.work.recover_stop(self.item,{},Verifier());self.assertEqual(self.journal.records()[-1]['state'],'workload-verified')
  with self.assertRaisesRegex(RuntimeError,'already verified'):self.work.recover_stop(self.item,{},Verifier())
 def test_runtime_class_replacement_refuses_resume(self):
  self.api.get_runtime_class=lambda name:{'metadata':{'name':name,'uid':'different'},'handler':'linux'}
  with self.assertRaisesRegex(RuntimeError,'binding changed'):self.work.recover_stop(self.item,{},Verifier())
if __name__=='__main__':unittest.main()
