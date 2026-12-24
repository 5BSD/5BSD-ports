import copy,importlib.util,json
from pathlib import Path
import unittest
s=importlib.util.spec_from_file_location('service',Path(__file__).with_name('linux-service-network-smoke.py'));m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Tests(unittest.TestCase):
 def test_waits_for_owned_slices_and_ignores_other_service(self):
  owned={'metadata':{'ownerReferences':[{'uid':'owned'}]}}
  other={'metadata':{'ownerReferences':[{'uid':'other'}]}}
  snapshots=iter([[owned,other],[other]]);sleeps=[]
  m.wait_owned_slices_absent(lambda:next(snapshots),'owned',100,clock=lambda:1,sleep=lambda n:sleeps.append(n))
  self.assertEqual(sleeps,[5])
 def test_slice_cleanup_timeout(self):
  item={'metadata':{'ownerReferences':[{'uid':'owned'}]}}
  ticks=iter([1,100]);sleeps=[]
  with self.assertRaisesRegex(RuntimeError,'EndpointSlice cleanup timeout'):
   m.wait_owned_slices_absent(lambda:[item],'owned',100,clock=lambda:next(ticks),sleep=lambda n:sleeps.append(n))
  self.assertEqual(sleeps,[5])
 def test_sanitized_observed_endpoints(self):
  item=json.loads(Path(__file__).with_name('linux-service-endpoints-fixture.json').read_text())
  self.assertTrue(m.verified_endpoints([item],'service-uid','pod-uid','192.0.2.10'))
 def test_ready_owned_endpoint_and_ports(self):
  item={'metadata':{'ownerReferences':[{'kind':'Service','uid':'svc'}]},'ports':[{'protocol':'TCP','port':18888},{'protocol':'UDP','port':18888}],'endpoints':[{'conditions':{'ready':True},'targetRef':{'uid':'pod'},'addresses':['192.0.2.2']}]}
  self.assertTrue(m.verified_endpoints([item],'svc','pod','192.0.2.2'))
  for mutate in ('owner','port','ready','uid','address'):
   b=copy.deepcopy(item)
   if mutate=='owner':b['metadata']['ownerReferences'][0]['uid']='other'
   if mutate=='port':b['ports'].pop()
   if mutate=='ready':b['endpoints'][0]['conditions']['ready']=False
   if mutate=='uid':b['endpoints'][0]['targetRef']['uid']='other'
   if mutate=='address':b['endpoints'][0]['addresses']=['192.0.2.3']
   with self.subTest(mutate=mutate):self.assertFalse(m.verified_endpoints([b],'svc','pod','192.0.2.2'))
 def test_uid_precondition(self):
  self.assertEqual(m.delete_options('uid')['preconditions'],{'uid':'uid'})
  with self.assertRaises(RuntimeError):m.delete_options('')
if __name__=='__main__':unittest.main()
