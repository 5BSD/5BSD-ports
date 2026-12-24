import copy, importlib.util, urllib.error, unittest
from pathlib import Path
s=importlib.util.spec_from_file_location('smoke', Path(__file__).resolve().with_name('native_dns_api_smoke.py'));m=importlib.util.module_from_spec(s);s.loader.exec_module(m)

class Tests(unittest.TestCase):
 def setUp(self):
  self.token='0123456789abcdef01234567';self.obj=m.own.make_objects('ns',self.token,'node','r@sha256:'+'a'*64,'coredns')[0];self.obj['metadata']['uid']='uid1'
 def test_recover_lost_create_response(self):
  calls=[]
  def req(method,path,data):
   calls.append(method)
   if method=='POST':raise TimeoutError('lost response')
   return self.obj
  uid,err=m.create_owned(req,'/configs',self.obj,self.token,5)
  self.assertEqual((uid,calls),('uid1',['POST','GET']));self.assertIn('lost response',err)
 def test_wrong_owner_is_not_recovered(self):
  def req(method,path,data):
   if method=='POST':raise TimeoutError()
   return {'metadata':{'name':self.obj['metadata']['name'],'namespace':'ns','uid':'other','labels':{m.own.TOKEN_LABEL:'other'}}}
  with self.assertRaisesRegex(RuntimeError,'indeterminate create.*ownership mismatch'):m.create_owned(req,'/configs',self.obj,self.token,1)
 def test_query_both_retries_and_preserves_timeout(self):
  calls=[];ticks=iter([0,1,2])
  def ask(ip,port,name,expected,protocol):
   calls.append(protocol)
   if len(calls)==1:raise OSError('not ready')
   return [expected]
  result=m.query_both('127.0.0.1',1053,'x','10.0.0.1',10,ask=ask,clock=lambda:next(ticks),sleep=lambda _:None)
  self.assertEqual(calls,['udp','udp','tcp']);self.assertEqual(set(result),{'udp','tcp'})
  with self.assertRaisesRegex(RuntimeError,'DNS queries did not converge'):
   m.query_both('127.0.0.1',1053,'x','10.0.0.1',0,ask=lambda *a:(_ for _ in ()).throw(OSError('blocked')),clock=lambda:0,sleep=lambda _:None)
 def test_endpoint_ownership_and_readiness(self):
  item={'metadata':{'ownerReferences':[{'kind':'Service','uid':'svc'}]},'endpoints':[{'targetRef':{'uid':'pod'},'addresses':['10.0.0.2'],'conditions':{'ready':True}}]}
  self.assertTrue(m.verify_endpoints([item],'svc','pod','10.0.0.2'))
  self.assertFalse(m.verify_endpoints([],'svc','pod','10.0.0.2'))
  self.assertEqual(m.owned_slices_remaining([item],'svc'),[item])
  self.assertEqual(m.owned_slices_remaining([item],'different'),[])
  with self.assertRaisesRegex(RuntimeError,'owner'):m.verify_endpoints([item],'other','pod','10.0.0.2')
  with self.assertRaisesRegex(RuntimeError,'endpoint'):m.verify_endpoints([item],'svc','other','10.0.0.2')
 def test_admission_mutations_rejected(self):
  pod=m.own.make_objects('ns',self.token,'node','r@sha256:'+'a'*64,'coredns')[1]
  name=pod['metadata']['name'];m.verify_pod_spec(pod,'node','coredns','r@sha256:'+'a'*64,name)
  for field,value in [('nodeName','other'),('serviceAccountName','other'),('hostNetwork',True),('runtimeClassName','other'),('initContainers',[{}])]:
   altered=copy.deepcopy(pod);altered['spec'][field]=value
   with self.assertRaises(RuntimeError):m.verify_pod_spec(altered,'node','coredns','r@sha256:'+'a'*64,name)
  altered=copy.deepcopy(pod);altered['spec']['containers'][0]['image']='bad'
  with self.assertRaises(RuntimeError):m.verify_pod_spec(altered,'node','coredns','r@sha256:'+'a'*64,name)
 def test_corefile_identity_and_immutability(self):
  cfg=copy.deepcopy(self.obj);m.verify_config(cfg,self.obj,'ns',self.token,'uid1')
  for key,value in [('immutable',False),('data',{'Corefile':'malicious'}),('binaryData',{'Corefile':'QQ=='})]:
   changed=copy.deepcopy(cfg);changed[key]=value
   with self.assertRaisesRegex(RuntimeError,'Corefile data changed'):m.verify_config(changed,self.obj,'ns',self.token,'uid1')
 def test_service_identity_and_ports_must_remain_stable(self):
  svc=m.own.make_objects('ns',self.token,'node','r@sha256:'+'a'*64,'coredns')[3]
  actual=copy.deepcopy(svc);actual['metadata']['uid']='uid';actual['spec']['clusterIP']='10.97.0.5'
  self.assertEqual(m.verify_service(actual,svc,'ns',self.token,'uid'),'10.97.0.5')
  for field,value in [('clusterIP','10.97.0.6'),('selector',{}),('ports',[])]:
   changed=copy.deepcopy(actual);changed['spec'][field]=value
   with self.assertRaises((RuntimeError,ValueError)):m.verify_service(changed,svc,'ns',self.token,'uid','10.97.0.5')
  changed=copy.deepcopy(actual);changed['metadata']['uid']='replacement'
  with self.assertRaisesRegex(RuntimeError,'UID'):m.verify_service(changed,svc,'ns',self.token,'uid')
 def test_rbac_checks_match_informers(self):
  self.assertEqual(set(m.required_rbac_checks()),{(v,r) for r in ('services','namespaces','endpointslices.discovery.k8s.io') for v in ('list','watch')})
 def test_ambiguous_delete_eventually_gone(self):
  calls=[]
  def req(method,path,data):
   calls.append((method,data))
   if method=='DELETE':raise TimeoutError('accepted, reply lost')
   if len(calls)>1:raise urllib.error.HTTPError(path,404,'missing',None,None)
   return self.obj
  m.delete_owned(req,'/configs',self.obj['metadata']['name'],'ns',self.token,'uid1',3,clock=lambda:0,sleep=lambda _:None)
  self.assertEqual([x[0] for x in calls],['GET','DELETE','GET'])
  self.assertEqual(calls[1][1]['preconditions'],{'uid':'uid1'})
 def test_delete_refuses_replacement(self):
  obj=copy.deepcopy(self.obj);obj['metadata']['uid']='different';calls=[]
  def req(method,path,data):calls.append(method);return obj
  with self.assertRaisesRegex(RuntimeError,'UID changed'):m.delete_owned(req,'/configs',obj['metadata']['name'],'ns',self.token,'uid1',1)
  self.assertEqual(calls,['GET'])
 def test_delete_timeout_is_failure(self):
  def req(method,path,data):return self.obj
  with self.assertRaisesRegex(RuntimeError,'cleanup timed out'):m.delete_owned(req,'/configs',self.obj['metadata']['name'],'ns',self.token,'uid1',0,clock=lambda:0,sleep=lambda _:None)
 def test_cri_binds_runtime_and_image_endpoint(self):
  args=m.cri_command('/bin/crictl','unix:///var/run/crio.sock')
  self.assertEqual(args[args.index('--runtime-endpoint')+1],args[args.index('--image-endpoint')+1])
  self.assertEqual(args[-2:],['--timeout','120s'])
 def test_missing_create_is_indeterminate(self):
  def req(method,path,data):
   if method=='POST':raise TimeoutError()
   raise urllib.error.HTTPError(path,404,'missing',None,None)
  with self.assertRaisesRegex(RuntimeError,'indeterminate create'):m.create_owned(req,'/configs',self.obj,self.token,0)
if __name__=='__main__':unittest.main()
