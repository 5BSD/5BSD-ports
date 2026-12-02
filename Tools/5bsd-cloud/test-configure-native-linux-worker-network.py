import importlib.util
from pathlib import Path
import unittest
import json
import tempfile
import sys
import subprocess
from unittest.mock import patch
p=Path(__file__).with_name('configure-native-linux-worker-network.py')
s=importlib.util.spec_from_file_location('native_linux_network',p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)

class Plan(unittest.TestCase):
 def test_generates_cidr_specific_route_and_cni(self):
  script=m.plan('10.245.1.0/24','10.245.2.0/24','172.30.56.2','172.30.56.3','10.245.0.0/16','1.1.1+ds1-3ubuntu0.24.04.3')
  for expected in ('10.245.1.0/24','10.245.1.1','10.245.2.0/24','172.30.56.3',
                   'ctr -n k8s.io containers list -q','ip route add','containernetworking-plugins=1.1.1+ds1-3ubuntu0.24.04.3'):
   self.assertIn(expected,script)
  self.assertNotIn('172.30.57.',script)
  self.assertIn('\"ipMasq\": false',script)
  peer_preflight,peer_apply=m.peer_route('10.245.1.0/24','172.30.56.2','172.30.56.3')
  self.assertIn('filter_local',peer_preflight);self.assertIn('10.245.1.0/24',peer_apply)
 def test_rejects_wrong_networks_and_package_injection(self):
  good=['10.245.1.0/24','10.245.2.0/24','172.30.56.2','172.30.56.3','10.245.0.0/16','1.2-3']
  changes=[(0,'10.245.2.0/24'),(0,'10.245.1.1/24'),(1,'10.246.1.0/24'),
           (3,'172.30.57.3'),(3,'172.30.56.2'),(4,'172.30.56.0/24'),(5,'1;reboot')]
  for index,value in changes:
   args=good.copy();args[index]=value
   with self.subTest(index=index,value=value),self.assertRaises(ValueError):m.plan(*args)

class Protocol(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.work=self.root/'out';self.worker=self.root/'worker';self.cp=self.root/'cp';self.worker.mkdir();self.cp.mkdir();self.peer=self.root/'peer';self.peer.mkdir()
  for f in (self.worker/'known_hosts',self.worker/'id_ed25519',self.cp/'known_hosts',self.root/'key',self.peer/'known_hosts',self.root/'peerkey'):f.write_text('synthetic')
  self.calls=[]
  self.args=['tool','--work',str(self.work),'--worker',str(self.worker),'--control-plane',str(self.cp),
             '--control-plane-key',str(self.root/'key'),'--peer',str(self.peer),'--peer-key',str(self.root/'peerkey'),'--node-cidr','10.245.1.0/24',
             '--peer-cidr','10.245.2.0/24','--version','1.2-3']
 def run_case(self, mismatch=False, fail=False, bad_cluster=False):
  original=Path.is_relative_to
  def rel(path,*other):return True if other==('/usr/obj',) else original(path,*other)
  def fake(args,**kw):
   assert args[args.index('-F')+1]=='/dev/null'
   for option in ('IdentitiesOnly=yes','ForwardAgent=no','ClearAllForwardings=yes','GlobalKnownHostsFile=/dev/null','StrictHostKeyChecking=yes'):
    assert option in args
   command=args[-1];self.calls.append((command,kw.get('input')))
   if 'get configmap kubeadm-config' in command:
    cidr='10.246.0.0/16' if bad_cluster else '10.245.0.0/16'
    return subprocess.CompletedProcess(args,0,json.dumps({'data':{'ClusterConfiguration':'networking:\n  podSubnet: '+cidr+'\n'}}).encode(),b'')
   if 'get node ' in command:
    linux='linux-native-worker' in command;name='linux-native-worker' if linux else '5bsd-native-worker'
    obj={'metadata':{'name':name},'spec':{'podCIDR':('10.245.9.0/24' if mismatch and linux else '10.245.1.0/24' if linux else '10.245.2.0/24')},
         'status':{'nodeInfo':{'operatingSystem':'linux' if linux else 'freebsd'},'addresses':[{'type':'InternalIP','address':'172.30.56.2' if linux else '172.30.56.3'}]}}
    return subprocess.CompletedProcess(args,0,json.dumps(obj).encode(),b'')
   if fail and command=='sudo sh -s':raise subprocess.CalledProcessError(1,args,output=b'failed',stderr=b'error')
   return subprocess.CompletedProcess(args,0,b'ok',b'')
  with patch.object(Path,'is_relative_to',rel),patch.object(sys,'argv',self.args),patch.object(m.subprocess,'run',fake):
   return m.main()
 def test_api_mismatch_refuses_all_worker_mutation(self):
  self.assertEqual(self.run_case(mismatch=True),1)
  self.assertEqual(len(self.calls),2)
  self.assertEqual(json.loads((self.work/'result.json').read_text())['stage'],'api-node-assignment')
 def test_configure_only_after_both_nodes_verified(self):
  self.assertEqual(self.run_case(),0)
  self.assertEqual(len(self.calls),6)
  self.assertIn('get configmap kubeadm-config',self.calls[0][0])
  self.assertIn('get node linux-native-worker',self.calls[1][0])
  self.assertIn('get node 5bsd-native-worker',self.calls[2][0])
  self.assertIn('5bsd-cloud-disposable',self.calls[3][0])
  self.assertEqual(self.calls[4][0],'sudo sh -s')
  self.assertIn(b'10.245.2.0/24',self.calls[4][1])
  self.assertIn('route -n add -net',self.calls[5][0])
  self.assertEqual(json.loads((self.work/'result.json').read_text())['result'],'CONFIGURED_NOT_TRAFFIC_QUALIFIED')
 def test_wrong_api_cluster_refuses_all_mutations(self):
  self.assertEqual(self.run_case(bad_cluster=True),1);self.assertEqual(len(self.calls),1)
 def test_failure_keeps_inspection_evidence(self):
  self.assertEqual(self.run_case(fail=True),1)
  self.assertEqual(json.loads((self.work/'result.json').read_text())['result'],'FAIL_INSPECT_BEFORE_RETRY')
  self.assertIn(b'failed',(self.work/'configure.log').read_bytes())
 def use_local(self):
  self.args=['tool','--work',str(self.work),'--worker',str(self.worker),'--control-plane',str(self.cp),
             '--control-plane-key',str(self.root/'key'),'--node-cidr','10.245.1.0/24','--version','1.2-3','--local-only']
 def test_local_phase_does_not_require_or_configure_peer(self):
  self.use_local();self.assertEqual(self.run_case(),0)
  self.assertEqual(len(self.calls),3)
  self.assertIn('get node linux-native-worker',self.calls[1][0]);self.assertEqual(self.calls[2][0],'sudo sh -s')
  script=self.calls[2][1];self.assertNotIn(b'ip route add',script);self.assertNotIn(b'90-native-peer-pods',script)
  self.assertTrue(json.loads((self.work/'result.json').read_text())['local_only'])
 def test_local_phase_rejects_mismatched_node(self):
  self.use_local();self.assertEqual(self.run_case(mismatch=True),1);self.assertEqual(len(self.calls),2)

if __name__=='__main__':unittest.main()
