import importlib.util,json,unittest,urllib.error,subprocess
from pathlib import Path
root=Path(__file__).parent
spec=importlib.util.spec_from_file_location('dns',root/'linux-dns-smoke.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Command(unittest.TestCase):
 def test_runtime_command_executes_with_configured_timeout(self):
  self.assertEqual(m.run_command(['/bin/echo','ready'],120),'ready')
  with self.assertRaises(subprocess.CalledProcessError):m.run_command(['/usr/bin/false'],120)
class AnswerService(unittest.TestCase):
 def test_answer_binds_actual_service_identity_and_ip(self):
  service={'metadata':{'name':'kubernetes','namespace':'default','uid':'service-id'},'spec':{'clusterIP':'10.97.0.1'}}
  self.assertEqual(m.answer_service('kubernetes.default.svc.cluster.local','10.97.0.1',service),('kubernetes','default'))
  for query,ip in [('kubernetes.default.svc.cluster.local','10.97.0.2'),('kubernetes.other.svc.cluster.local','10.97.0.1'),('kubernetes.default.example','10.97.0.1')]:
   with self.assertRaises(RuntimeError):m.answer_service(query,ip,service)
class Endpoints(unittest.TestCase):
 def test_fixture_and_null(self):
  data=json.loads((root/'fixtures/dns-endpoints-sanitized.json').read_text())
  self.assertEqual(m.endpoint_records(data['items']),[('pod-test','10.244.0.11',True)])
  self.assertEqual(m.endpoint_records([{'endpoints':None}]),[])
 def test_missing_address_and_reference_are_not_discarded(self):
  self.assertEqual(m.endpoint_records([{'endpoints':[{'addresses':None,'targetRef':None,'conditions':None}]}]),[(None,None,None)])
 def test_delayed_appearance(self):
  samples=iter([[{'endpoints':None}],[{'endpoints':[{'addresses':['10.1.0.2'],'targetRef':{'uid':'x'},'conditions':{'ready':True}}]}]])
  t=[0]
  def sleep(n):t[0]+=n
  got=m.wait_endpoints(lambda:next(samples),lambda x:('x','10.1.0.2',True) in x,20,lambda:t[0],sleep)
  self.assertEqual(got,[('x','10.1.0.2',True)])
 def test_removal_waits_for_unready_endpoint(self):
  samples=iter([[{'endpoints':[{'addresses':['10.1.0.2'],'targetRef':{'uid':'x'},'conditions':{'ready':False}}]}],[{'endpoints':None}]])
  t=[0]
  def sleep(n):t[0]+=n
  m.wait_endpoints(lambda:next(samples),lambda x:not any(uid=='x' for uid,ip,ready in x),20,lambda:t[0],sleep)
  self.assertEqual(t[0],5)
 def test_reject_foreign_slice_owner(self):
  data=json.loads((root/'fixtures/dns-endpoints-sanitized.json').read_text())['items']
  self.assertEqual(m.validate_slice_owners(data,'service-test'),data)
  with self.assertRaisesRegex(RuntimeError,'owner'):m.validate_slice_owners(data,'other')
 def test_uid_precondition(self):
  self.assertEqual(m.delete_options('owned')['preconditions'],{'uid':'owned'})
  with self.assertRaises(RuntimeError):m.delete_options('')
 def test_recovery_waits_for_accepted_create(self):
  t=[0];calls=[0]
  def fetch():
   calls[0]+=1
   if calls[0]<3:raise urllib.error.HTTPError('url',404,'missing',{},None)
   return {'metadata':{'name':'owned','namespace':'ns','uid':'u','labels':{'5bsd-dns-smoke':'token'}}}
  self.assertEqual(m.recover_created_pod(fetch,'owned','ns','token',20,lambda:t[0],lambda n:t.__setitem__(0,t[0]+n)),'u')
  self.assertEqual(calls[0],3)
 def test_recovery_rejects_foreign_and_reports_indeterminate(self):
  foreign=lambda:{'metadata':{'name':'owned','namespace':'ns','uid':'u','labels':{'5bsd-dns-smoke':'other'}}}
  with self.assertRaisesRegex(RuntimeError,'unowned'):m.recover_created_pod(foreign,'owned','ns','token',0,lambda:0,lambda n:None)
  def missing():raise urllib.error.HTTPError('url',404,'missing',{},None)
  with self.assertRaisesRegex(RuntimeError,'indeterminate'):m.recover_created_pod(missing,'owned','ns','token',0,lambda:0,lambda n:None)
 def test_concurrent_endpoint_fails_closed(self):
  m.require_exclusive([('owned','10.1.0.2',False)],'owned','10.1.0.2')
  for records in [[('other','10.1.0.3',True)],[('owned','10.1.0.2',True),('other','10.1.0.3',False)],[(None,None,None)]]:
   with self.assertRaisesRegex(RuntimeError,'concurrent'):m.require_exclusive(records,'owned','10.1.0.2')
 def test_timeout(self):
  t=[0]
  def sleep(n):t[0]+=n
  with self.assertRaisesRegex(RuntimeError,'timed out'):
   m.wait_endpoints(lambda:[],lambda x:False,10,lambda:t[0],sleep)
if __name__=='__main__':unittest.main()
