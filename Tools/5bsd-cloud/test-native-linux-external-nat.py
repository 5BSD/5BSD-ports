import importlib.util
from pathlib import Path
import unittest
import os
import subprocess
import tempfile
s=importlib.util.spec_from_file_location('nat',Path(__file__).with_name('native-linux-external-nat.py'))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class NAT(unittest.TestCase):
 def test_egress_rule_excludes_all_cluster_pods(self):
  sh,unit=m.render('10.245.1.0/24','10.245.0.0/16')
  self.assertIn('-s 10.245.1.0/24 ! -d 10.245.0.0/16 -o nat0 -j MASQUERADE',sh)
  self.assertIn('-C POSTROUTING',sh);self.assertIn('-A POSTROUTING',sh);self.assertIn('-D POSTROUTING',sh)
  self.assertIn('RemainAfterExit=yes',unit)
 def test_unsafe_networks_rejected(self):
  for node,cluster in [('10.245.1.0/24','10.246.0.0/16'),('10.0.2.0/24','10.0.0.0/16'),('10.245.1.0/25','10.245.0.0/16')]:
   with self.subTest(node=node),self.assertRaises(ValueError):m.render(node,cluster)

 def test_idempotence_error_and_delete_failure_propagation(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);fake=root/'iptables';state=root/'state';script=root/'egress'
   fake.write_text("""#!/usr/local/bin/python3.12
import os,pathlib,sys
state=pathlib.Path(os.environ['TEST_NAT_STATE']);a=sys.argv[1:]
if os.environ.get('TEST_NAT_ERROR')=='check' and '-C' in a:sys.exit(2)
if '-C' in a:sys.exit(0 if state.exists() else 1)
if '-A' in a:state.write_text('rule');sys.exit(0)
if '-D' in a:
 if os.environ.get('TEST_NAT_ERROR')=='delete':sys.exit(2)
 state.unlink();sys.exit(0)
sys.exit(3)
""");fake.chmod(0o700)
   sh,_=m.render('10.245.1.0/24','10.245.0.0/16');script.write_text(sh.replace('/usr/sbin/iptables',str(fake)))
   env={**os.environ,'TEST_NAT_STATE':str(state)}
   def run(action,**extra):return subprocess.run(['/bin/sh',str(script),action],env={**env,**extra},capture_output=True)
   self.assertEqual(run('start').returncode,0);self.assertTrue(state.exists())
   self.assertEqual(run('start').returncode,0)
   self.assertNotEqual(run('stop',TEST_NAT_ERROR='delete').returncode,0);self.assertTrue(state.exists())
   self.assertNotEqual(run('start',TEST_NAT_ERROR='check').returncode,0)
   self.assertEqual(run('stop').returncode,0);self.assertFalse(state.exists())
   self.assertEqual(run('stop').returncode,0)
if __name__=='__main__':unittest.main()
