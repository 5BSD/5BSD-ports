import importlib.util
from pathlib import Path
import unittest
import json
import sys
import tempfile
import subprocess
from unittest.mock import patch
s=importlib.util.spec_from_file_location('address',Path(__file__).with_name('native-worker-address.py'))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Address(unittest.TestCase):
 def test_guarded_actual_identity(self):
  pre,apply=m.render('worker-qualification-r3','172.30.56.3')
  for text in ('worker-qualification-r3','5bsd-cloud-disposable','/etc/rc.conf.d/netif','ifconfig vtnet1','kubelet status'):
   self.assertIn(text,pre)
  self.assertIn('inet 172.30.56.3/24 alias',apply)
  self.assertIn('ifconfig_vtnet1_alias0="inet 172.30.56.3/24"',apply)
 def test_rejects_bad_identity_and_reserved_or_wrong_address(self):
  for host,ip in [('bad;reboot','172.30.56.3'),('worker-qualification-r3','172.30.56.1'),
                  ('worker-qualification-r3','172.30.56.2'),('worker-qualification-r3','172.30.55.3'),('worker-qualification-r3','172.30.56.255')]:
   with self.subTest(host=host,ip=ip),self.assertRaises(ValueError):m.render(host,ip)

 def test_preflight_failure_never_applies_address(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);worker=root/'worker';worker.mkdir();(worker/'known_hosts').write_text('fixture');key=root/'key';key.write_text('fixture')
   args=['address','--worker',str(worker),'--key',str(key),'--work',str(root/'out')];calls=[]
   def fake(command,**kw):
    assert command[command.index('-F')+1] == '/dev/null'
    for option in ('IdentitiesOnly=yes','ForwardAgent=no','ClearAllForwardings=yes','GlobalKnownHostsFile=/dev/null','StrictHostKeyChecking=yes'):
     assert option in command
    calls.append(command[-1]);raise subprocess.CalledProcessError(1,command,output='',stderr='refused')
   old=Path.is_relative_to
   def rel(path,*other):return True if other==('/usr/obj',) else old(path,*other)
   with patch.object(sys,'argv',args),patch.object(Path,'is_relative_to',rel),patch.object(subprocess,'run',fake):
    self.assertEqual(m.main(),1)
   self.assertEqual(len(calls),1)
   self.assertEqual(json.loads((root/'out/result.json').read_text())['stage'],'preflight')
if __name__=='__main__':unittest.main()
