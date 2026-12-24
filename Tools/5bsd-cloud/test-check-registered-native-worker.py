import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
s=importlib.util.spec_from_file_location('ready',Path(__file__).with_name('check-registered-native-worker.py'))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Ready(unittest.TestCase):
 def setUp(self):
  self.expected={'name':'5bsd-native-worker','operating_system':'freebsd','internal_ip':'172.30.56.3','pod_cidr':'10.245.1.0/24'}
  self.node={'metadata':{'name':'5bsd-native-worker'},'spec':{'podCIDR':'10.245.1.0/24'},'status':{'nodeInfo':{'operatingSystem':'freebsd'},'addresses':[{'type':'InternalIP','address':'172.30.56.3'}],'conditions':[{'type':'Ready','status':'True'}]}}
 def test_exact_identity_cidr_and_ready(self):
  m.check(self.node,self.expected)
  for section,key,value in [('metadata','name','other'),('spec','podCIDR','10.245.2.0/24')]:
   node=copy.deepcopy(self.node);node[section][key]=value
   with self.assertRaises(ValueError):m.check(node,self.expected)
  node=copy.deepcopy(self.node);node['status']['conditions'][0]['status']='False'
  with self.assertRaises(ValueError):m.check(node,self.expected)
 def test_separate_ready_phase_never_joins(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);cp=root/'cp';cp.mkdir();(cp/'known_hosts').write_text('fixture');key=root/'key';key.write_text('fixture')
   join=root/'join.json';join.write_text(json.dumps({'result':'NODE_REGISTERED_NOT_READY_QUALIFIED','kubeadm_join_succeeded':True,'node_info':self.expected}))
   args=['check','--join-result',str(join),'--control-plane',str(cp),'--key',str(key),'--work',str(root/'work')]
   calls=[]
   def fake(cmd,**kw):
    assert cmd[cmd.index('-F')+1]=='/dev/null'
    for option in ('IdentitiesOnly=yes','ForwardAgent=no','ClearAllForwardings=yes','GlobalKnownHostsFile=/dev/null','StrictHostKeyChecking=yes'):
     assert option in cmd
    calls.append(cmd[-1]);return subprocess.CompletedProcess(cmd,0,json.dumps(self.node) if 'get node' in cmd[-1] else '', '')
   old=Path.is_relative_to
   def rel(path,*other):return True if other==('/usr/obj',) else old(path,*other)
   with patch.object(sys,'argv',args),patch.object(Path,'is_relative_to',rel),patch.object(m.subprocess,'run',fake):
    self.assertEqual(m.main(),0)
   self.assertEqual(len(calls),2);self.assertFalse(any('kubeadm join' in c for c in calls))
   self.assertEqual(json.loads((root/'work/result.json').read_text())['result'],'NODE_READY')
if __name__=='__main__':unittest.main()
