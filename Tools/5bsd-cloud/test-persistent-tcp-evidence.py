#!/usr/bin/env python3.12
import copy
import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location('lifecycle',Path(__file__).with_name('check-udp-service-lifecycle-lab.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def inventory(now=100,age=10):
 wire={'family':4,'rdomain':0,'addresses':['10.244.1.3','10.96.1.9'],'ports':[41200,5353]}
 stack=copy.deepcopy(wire);stack['addresses'][1]='10.244.1.4'
 return {'schema_version':1,'collector':'5bsd-pf-state-inventory-v1','clock':'guest-monotonic','complete':True,
 'collection_started':{'seconds':now,'nanoseconds':0},'collection_finished':{'seconds':now,'nanoseconds':100},
 'states':[{'id':'0000000000000011','creator_id':'00000022','protocol':6,'direction':'in','interface':'vnet0',
 'wire':wire,'stack':stack,'age_seconds':age,'expires_in_seconds':86400,'timeout_class':4}]}

def snapshot(value):return m.base.correlate_states(value,['10.244.1.3',41200],['10.96.1.9',5353],['10.244.1.4',5353],protocol=6)

class Tests(unittest.TestCase):
 def test_same_typed_state_and_creation_interval_pass(self):self.assertTrue(m.same_tcp_state(snapshot(inventory()),snapshot(inventory(110,20))))
 def test_replacement_or_reconnect_cannot_pass(self):
  baseline=snapshot(inventory())
  for field,value in [('id','0000000000000012'),('creator_id','00000023'),('interface','vnet1'),('age_seconds',0),('expires_in_seconds',0)]:
   raw=inventory(110,20);raw['states'][0][field]=value
   self.assertFalse(m.same_tcp_state(baseline,snapshot(raw)),field)
 def test_missing_ambiguous_or_changed_translation_cannot_pass(self):
  baseline=snapshot(inventory())
  raw=inventory(110,20);raw['states']=[]
  self.assertFalse(m.same_tcp_state(baseline,snapshot(raw)))
  raw=inventory(110,20);extra=copy.deepcopy(raw['states'][0]);extra['id']='0000000000000012';raw['states'].append(extra)
  self.assertFalse(m.same_tcp_state(baseline,snapshot(raw)))
  raw=inventory(110,20);raw['states'][0]['stack']['addresses'][1]='10.244.1.8'
  self.assertFalse(m.same_tcp_state(baseline,snapshot(raw)))
 def client(self):
  c=object.__new__(m.PersistentTCPClient);c.connection_id=None;c.destination='10.96.1.9';c.port=5353;c.records=[{}];return c
 def result(self):return {'protocol':'tcp','connections':1,'connection_id':'a'*32,'sequence':1,'peer':['10.96.1.9',5353]}
 def test_client_identity_and_sequence_never_reset(self):
  c=self.client();r=self.result();c.validate_connection(r)
  c.records.append({});r['sequence']=2;c.validate_connection(r)
  for field,value in [('connection_id','b'*32),('sequence',1),('connections',2),('protocol','udp'),('peer',['10.96.1.8',5353])]:
   changed=copy.deepcopy(r);changed[field]=value
   with self.assertRaises(RuntimeError,msg=field):c.validate_connection(changed)
 def test_udp_state_not_mistaken_for_tcp_control(self):
  raw=inventory();raw['states'][0]['protocol']=17
  self.assertEqual(snapshot(raw)['classification'],'absent')

if __name__=='__main__':unittest.main()
