import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
s=importlib.util.spec_from_file_location('natconfig',Path(__file__).with_name('configure-native-linux-external-nat.py'))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Protocol(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  self.worker=self.root/'worker';self.worker.mkdir();(self.worker/'known_hosts').write_bytes(b'pin');(self.worker/'id_ed25519').write_text('key')
  self.receipt=self.root/'cni.json';self.result={'result':'CONFIGURED_NOT_TRAFFIC_QUALIFIED','worker_ip':'172.30.56.2',
    'worker_hostkey_sha256':hashlib.sha256(b'pin').hexdigest(),'cni_config_sha256':'a'*64,'cluster_cidr':'10.245.0.0/16','node_cidr':'10.245.1.0/24'}
  self.receipt.write_text(json.dumps(self.result));self.calls=[];self.commands=[]
  self.argv=['nat','--worker',str(self.worker),'--cni-result',str(self.receipt),'--work',str(self.root/'work')]
 def invoke(self, fail=False):
  old=Path.is_relative_to
  def rel(path,*other):return True if other==('/usr/obj',) else old(path,*other)
  def fake(args,**kw):
   self.calls.append(kw['input']);self.commands.append(args)
   if fail and len(self.calls)==1:raise subprocess.CalledProcessError(1,args,output=b'',stderr=b'refused')
   return subprocess.CompletedProcess(args,0,b'ok',b'')
  with patch.object(Path,'is_relative_to',rel),patch.object(sys,'argv',self.argv),patch.object(subprocess,'run',fake):return m.main()
 def test_stages_persistent_rule_only_after_preflight(self):
  self.assertEqual(self.invoke(),0);self.assertEqual(len(self.calls),2)
  for cmd in self.commands:
   self.assertIn('-F',cmd);self.assertEqual(cmd[cmd.index('-F')+1],'/dev/null')
   for option in ('IdentitiesOnly=yes','ForwardAgent=no','ClearAllForwardings=yes','GlobalKnownHostsFile=/dev/null','StrictHostKeyChecking=yes'):
    self.assertIn(option,cmd)
  self.assertIn(b'/etc/5bsd-cloud-disposable',self.calls[0]);self.assertIn(b'! -d 10.245.0.0/16',self.calls[1])
  self.assertIn(b'a'*64,self.calls[0]);self.assertIn(b'a'*64,self.calls[1])
  self.assertEqual((self.root/'work/known_hosts').read_bytes(),b'pin')
  self.assertIn(b'systemctl enable --now',self.calls[1]);self.assertIn(b'systemd-analyze verify',self.calls[1])
  self.assertEqual(json.loads((self.root/'work/result.json').read_text())['result'],'NAT_CONFIGURED_NOT_TRAFFIC_QUALIFIED')
 def test_preflight_failure_does_not_apply(self):
  self.assertEqual(self.invoke(True),1);self.assertEqual(len(self.calls),1)
  self.assertEqual(json.loads((self.root/'work/result.json').read_text())['stage'],'preflight')
 def test_mismatched_cluster_assertion_blocks_remote(self):
  self.argv.extend(['--cluster-cidr','10.246.0.0/16'])
  with self.assertRaises(SystemExit):self.invoke()
  self.assertFalse(self.calls);self.assertFalse((self.root/'work').exists())
 def test_mismatched_host_blocks_remote(self):
  self.result['worker_hostkey_sha256']='0'*64;self.receipt.write_text(json.dumps(self.result))
  with self.assertRaises(SystemExit):self.invoke()
  self.assertFalse(self.calls);self.assertFalse((self.root/'work').exists())
if __name__=='__main__':unittest.main()
