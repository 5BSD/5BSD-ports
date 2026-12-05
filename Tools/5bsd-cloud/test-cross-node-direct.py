import importlib.util,json,unittest,urllib.error
from pathlib import Path
p=Path(__file__).with_name('cross-node-direct-candidate.py');s=importlib.util.spec_from_file_location('cross',p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
def missing():raise urllib.error.HTTPError('x',404,'gone',{},None)
def host(name):return {'node':name,'runtime_endpoint':'unix:///run/cri.sock','pod_cidr':'10.1.0.0/24','image':'image'}
class Tests(unittest.TestCase):
 def test_recovery_delayed_and_foreign(self):
  count=[0];clock=[0]
  def get():
   count[0]+=1
   if count[0]==1:missing()
   return {'metadata':{'name':'a','namespace':'n','uid':'id','labels':{'5bsd-cross-smoke':'t'}}}
  self.assertEqual(m.recover_create(get,'a','n','t',20,lambda:clock[0],lambda n:clock.__setitem__(0,clock[0]+n)),'id')
  with self.assertRaisesRegex(RuntimeError,'foreign'):m.recover_create(lambda:{'metadata':{'name':'a','namespace':'n','uid':'id','labels':{'5bsd-cross-smoke':'foreign'}}},'a','n','t',0,lambda:0,lambda n:None)
  with self.assertRaisesRegex(RuntimeError,'indeterminate'):m.recover_create(missing,'a','n','t',0,lambda:0,lambda n:None)
 def test_tcp_peer_and_nonce(self):
  self.assertEqual(m.verify_tcp_log('request path=/xyz peer=10.1.0.5:1234','xyz','10.1.0.5'),'request path=/xyz peer=10.1.0.5:1234')
  for log in ['request path=/xyz peer=10.1.0.6:1234','request path=/bad peer=10.1.0.5:1234','request path=/xyz peer=10.1.0.5:1234\nrequest path=/xyz peer=10.1.0.5:1234']:
   with self.assertRaises(RuntimeError):m.verify_tcp_log(log,'xyz','10.1.0.5')
 def test_udp(self):
  lines=[{'result':'PASS','observed':'reply','source':['10.1.0.1',41013],'peer':['10.2.0.1',18888],'tag':'B','expected_tag':'B','phase':'direct-AB'},{'result':'PASS','probes':1,'failures':0}]
  m.verify_udp(lines,'10.1.0.1','10.2.0.1','B','direct-AB')
  lines[0]['peer'][0]='10.2.0.2'
  with self.assertRaises(RuntimeError):m.verify_udp(lines,'10.1.0.1','10.2.0.1','B','direct-AB')
 def test_cleanup_both_hosts_and_uid_preconditions(self):
  calls=[];owned=[{'name':'a','uid':'u1','ip':'10.1.0.1','host':host('n1')},{'name':'b','uid':'u2','ip':'10.2.0.1','host':host('n2')}]
  def api(method,name,data):
   if method=='DELETE':calls.append((name,data['preconditions']['uid']));return {}
   missing()
  def check(h,uid,ip):return {'node':h['node'],'disposable':True,'runtime_endpoint':h['runtime_endpoint'],'pod_cidr':h['pod_cidr'],'pod_uid':uid,'pod_ip':ip,'sandboxes':[],'lease_exists':False}
  result=m.cleanup_owned(api,check,owned,100,lambda:0,lambda n:None)
  self.assertEqual(calls,[('b','u2'),('a','u1')]);self.assertTrue(all(x['result']=='PASS' for x in result.values()))
 def test_cleanup_failure_reported_and_other_host_still_cleaned(self):
  owned=[{'name':'a','uid':'u1','ip':'10.1.0.1','host':host('n1')},{'name':'b','uid':'u2','ip':'10.2.0.1','host':host('n2')}]
  def api(method,name,data):
   if method=='DELETE':return {}
   missing()
  def check(h,uid,ip):
   if h['node']=='n2':raise OSError('offline')
   return {'node':h['node'],'disposable':True,'runtime_endpoint':h['runtime_endpoint'],'pod_cidr':h['pod_cidr'],'pod_uid':uid,'pod_ip':ip,'sandboxes':[],'lease_exists':False}
  result=m.cleanup_owned(api,check,owned,0,lambda:0,lambda n:None)
  self.assertEqual(result['b']['result'],'FAIL');self.assertEqual(result['a']['result'],'PASS')
 def test_cleanup_deadline_is_per_host(self):
  t=[0];owned=[{'name':'a','uid':'u1','ip':'10.1.0.1','host':host('n1')},{'name':'b','uid':'u2','ip':'10.2.0.1','host':host('n2')}]
  def api(method,name,data):
   if method=='DELETE':return {}
   missing()
  calls={'n1':0,'n2':0}
  def check(h,uid,ip):
   calls[h['node']]+=1
   return {'node':h['node'],'disposable':True,'runtime_endpoint':h['runtime_endpoint'],'pod_cidr':h['pod_cidr'],'pod_uid':uid,'pod_ip':ip,'sandboxes':[] if h['node']=='n1' and calls['n1']>=2 else ['still-present'],'lease_exists':False}
  result=m.cleanup_owned(api,check,owned,5,lambda:t[0],lambda n:t.__setitem__(0,t[0]+n))
  self.assertEqual(result['b']['result'],'FAIL');self.assertEqual(result['a']['result'],'PASS');self.assertEqual(calls['n1'],2)
 def test_cleanup_rejects_wrong_lease_identity(self):
  h=host('n');r={'node':'n','disposable':True,'runtime_endpoint':h['runtime_endpoint'],'pod_cidr':h['pod_cidr'],'pod_uid':'wrong','pod_ip':'10.1.0.1','sandboxes':[],'lease_exists':False}
  with self.assertRaisesRegex(RuntimeError,'identity'):m.validate_host_receipt(r,h,'right','10.1.0.1')
 def test_scope_never_claims_udp_source_or_nat(self):
  scope=m.observation_scope();self.assertEqual(scope['udp_destination_source'],'NOT_MEASURED');self.assertEqual(scope['nat_source_preservation'],'NOT_MEASURED')
  case=m.case_result('a','b','token','peer',[]);self.assertEqual(case['tcp_destination_source'],'PASS');self.assertEqual(case['udp_connectivity'],'PASS');self.assertEqual(case['udp_destination_source'],'NOT_MEASURED')
 def test_runtimeclass_mapping(self):
  h={'runtime_class':'native','runtime_handler':'jail'}
  m.verify_runtime_class({'metadata':{'name':'native','uid':'u','resourceVersion':'1'},'handler':'jail'},h)
  with self.assertRaises(RuntimeError):m.verify_runtime_class({'metadata':{'name':'native','uid':'u','resourceVersion':'1'},'handler':'linux'},h)
  with self.assertRaises(RuntimeError):m.verify_runtime_class({},dict(h,runtime_class=None))
 def test_command_failure_even_valid_stdout(self):
  with self.assertRaisesRegex(RuntimeError,'failed'):m.command(['/bin/sh','-c','echo "{}"; echo transport >&2; exit 1'])
if __name__=='__main__':unittest.main()
