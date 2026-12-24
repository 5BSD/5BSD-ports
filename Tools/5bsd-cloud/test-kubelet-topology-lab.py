#!/usr/bin/env python3.12
"""Offline tests only; synthetic fixtures are not guest qualification evidence."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('checker',Path(__file__).with_name('check-kubelet-topology-lab.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def fixture():
    nodes=[{'node_id':0,'cores':[{'socket_id':0,'core_id':0,'thread_ids':[0,2]}]},
           {'node_id':1,'cores':[{'socket_id':1,'core_id':0,'thread_ids':[4,6]}]},
           {'node_id':2,'cores':[]}]
    return {'topology':nodes,'num_cores':4,'num_physical_cores':2,'num_sockets':2}, {'topology':copy.deepcopy(nodes),'online':[0,2,4,6]}

class Check(unittest.TestCase):
 def test_sparse_smt_repeated_core_ids_memory_only_domain(self):
    info,oracle=fixture()
    self.assertEqual(m.topology(info,oracle)['cpu_domain_socket_core'],[(0,0,0,0),(2,0,0,0),(4,1,1,0),(6,1,1,0)])
    info['topology'].reverse();info['topology'][2]['cores'][0]['thread_ids'].reverse()
    m.topology(info,oracle)
 def test_two_cpu_shapes(self):
    for nodes,cores,sockets in [
      ([{'node_id':0,'cores':[{'socket_id':0,'core_id':0,'thread_ids':[0,1]}]}],1,1),
      ([{'node_id':0,'cores':[{'socket_id':0,'core_id':0,'thread_ids':[0]},{'socket_id':0,'core_id':1,'thread_ids':[1]}]}],2,1),
      ([{'node_id':0,'cores':[{'socket_id':0,'core_id':0,'thread_ids':[0]},{'socket_id':1,'core_id':0,'thread_ids':[1]}]}],2,2)]:
      m.topology({'topology':nodes,'num_cores':2,'num_physical_cores':cores,'num_sockets':sockets},{'topology':nodes,'online':[0,1]})
 def test_bad_mapping(self):
    for case in ('counts-only','same-count-wrong-socket','duplicate-thread','duplicate-domain','missing-domain','cross-domain-core','invented-memory','bad-count','boolean-id'):
      info,oracle=fixture()
      if case=='counts-only':info['topology']=[]
      elif case=='same-count-wrong-socket':info['topology'][1]['cores'][0]['socket_id']=2
      elif case=='duplicate-thread':info['topology'][1]['cores'][0]['thread_ids']=[0,6]
      elif case=='duplicate-domain':info['topology'][1]['node_id']=0
      elif case=='missing-domain':info['topology'].pop()
      elif case=='cross-domain-core':info['topology'][1]['cores'][0]['socket_id']=0
      elif case=='invented-memory':info['topology'][0]['memory']=1024
      elif case=='bad-count':info['num_physical_cores']=4
      elif case=='boolean-id':info['topology'][0]['node_id']=False
      with self.subTest(case=case),self.assertRaises(ValueError):m.topology(info,oracle)
 def test_invalid_oracle(self):
    for ids in ([0,0,4,6],[0,2],[False,2,4,6]):
      info,oracle=fixture();oracle['online']=ids
      with self.assertRaises(ValueError):m.topology(info,oracle)
 def test_unavailable_preserves_capacity(self):
    good={'num_cores':2,'num_physical_cores':2,'num_sockets':0,'topology':None}
    m.unavailable(good,2,2)
    m.unavailable(dict(good,num_physical_cores=1),2,1)
    for field,value in [('num_cores',1),('num_sockets',1),('num_physical_cores',0),('topology',[{'node_id':0}])]:
      with self.assertRaises(ValueError):m.unavailable(dict(good,**{field:value}),2,2)
 def test_defaults_and_refusal_matrix(self):
    baseline={'kubeletconfig':{'cpuManagerPolicy':'none','memoryManagerPolicy':'None','topologyManagerPolicy':'none','topologyManagerScope':'container','address':'127.0.0.1'}}
    m.default_none({'kubeletconfig':{}})
    m.default_none(baseline)
    self.assertNotIn('cpu-static',m.CASES)
    self.assertNotIn('reserved-cpus',m.CASES)
    for case,(field,value,diagnostic) in m.CASES.items():
      attempted=copy.deepcopy(baseline);attempted['kubeletconfig'][field]=value
      with self.subTest(case=case):
        m.refusal(baseline,attempted,case,1,diagnostic)
        m.refusal(baseline,attempted,case,1,json.dumps({'err':diagnostic}))
        for code,log in [(0,diagnostic),(124,diagnostic),(137,diagnostic),(-9,diagnostic),(1,'cannot connect to runtime')]:
          with self.assertRaises(ValueError):m.refusal(baseline,attempted,case,code,log)
        attempted['kubeletconfig']['address']='0.0.0.0'
        with self.assertRaises(ValueError):m.refusal(baseline,attempted,case,1,diagnostic)
 def test_malformed_empty_fields(self):
    for field in m.EMPTY:
      for value in (0,False,True):
        with self.subTest(field=field,value=value),self.assertRaises(ValueError):
          m.default_none({'kubeletconfig':{field:value}})
    m.default_none({'kubeletconfig':{'cpuManagerPolicyOptions':None,'reservedMemory':[],'reservedSystemCPUs':''}})
    with self.assertRaises(ValueError):m.default_none({'kubeletconfig':{'reservedSystemCPUs':None}})
 def test_cli_scope_and_content_hash(self):
    info,oracle=fixture()
    with tempfile.TemporaryDirectory() as d:
      a,b=Path(d)/'machine.json',Path(d)/'oracle.json';a.write_text(json.dumps(info));b.write_text(json.dumps(oracle))
      r=subprocess.run([sys.executable,m.__file__,'mapping','--machine',str(a),'--oracle',str(b)],capture_output=True,text=True,check=True)
      result=json.loads(r.stdout)
      self.assertEqual(result['result'],'OFFLINE_EVIDENCE_CONSISTENT');self.assertFalse(result['live_run_verified'])
      self.assertEqual(len(result['input_sha256']['machine']),64)

if __name__=='__main__':unittest.main()
