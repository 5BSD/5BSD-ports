import importlib.util
from pathlib import Path
import unittest
import tempfile
import sys
import json
import hashlib
import subprocess
from unittest.mock import patch
s=importlib.util.spec_from_file_location('phases',Path(__file__).with_name('native-pf-phases.py'))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Phases(unittest.TestCase):
 def test_pre_registration_pf_and_post_registration_cni_are_separate(self):
  pre,apply,pin=m.pf_phase('worker-qualification-r3','pass\n')
  self.assertIn('net.pf.filter_local)" = 0',pre);self.assertNotIn('pod-cidr',apply)
  self.assertIn('pfctl -e',apply);self.assertNotIn('/usr/local/etc/cni/net.d/10-matching',apply)
  cni=m.cni_phase('worker-qualification-r3','10.245.1.0/24',pin,'b'*64)
  for expected in ('net.pf.filter_local)" = 1',pin,'b'*64,'10.245.1.0/24','10.245.1.1','crictl','10-matching.conflist'):
   self.assertIn(expected,cni)
  self.assertNotIn('pfctl -e',cni);self.assertIn('\"ipMasq\": false',cni)
  self.assertNotIn('hairpinMode',cni)  # the FreeBSD bridge plugin refuses it
 def test_invalid_inputs_refused(self):
  for cidr,pf,rules in [('10.246.1.0/24','a'*64,'b'*64),('10.245.1.0/25','a'*64,'b'*64),('10.245.1.0/24','x'*64,'b'*64)]:
   with self.subTest(cidr=cidr),self.assertRaises(ValueError):m.cni_phase('worker-qualification-r3',cidr,pf,rules)

class Protocol(unittest.TestCase):
 def test_pf_then_cni_uses_same_host_and_join_cidr(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);worker=root/'worker';worker.mkdir();host=worker/'known_hosts';host.write_bytes(b'host')
   key=root/'key';key.write_text('key');sample=root/'pf';sample.write_text('pass\n');calls=[]
   def fake(cmd,**kw):
    assert cmd[cmd.index('-F')+1]=='/dev/null'
    for option in ('IdentitiesOnly=yes','ForwardAgent=no','ClearAllForwardings=yes','GlobalKnownHostsFile=/dev/null','StrictHostKeyChecking=yes'):
     assert option in cmd
    script=kw.get('input',b'');calls.append(script)
    return subprocess.CompletedProcess(cmd,0,b'pass all\n' if b'pfctl -sr\n' in script else b'ok\n',b'')
   old=Path.is_relative_to
   def rel(path,*other):return True if other==('/usr/obj',) else old(path,*other)
   pf=root/'pf-result'
   argv=['pf','--phase','pf','--work',str(pf),'--worker',str(worker),'--key',str(key),'--ssh-port','25443','--pf-sample',str(sample)]
   with patch.object(sys,'argv',argv),patch.object(Path,'is_relative_to',rel),patch.object(subprocess,'run',fake):self.assertEqual(m.main(),0)
   receipt=json.loads((pf/'result.json').read_text());self.assertEqual(receipt['result'],'PF_CONFIGURED_NOT_TRAFFIC_QUALIFIED')
   join=root/'join.json';join.write_text(json.dumps({'result':'NODE_REGISTERED_NOT_READY_QUALIFIED','kubeadm_join_succeeded':True,
     'worker_known_hosts_sha256':hashlib.sha256(b'host').hexdigest(),
     'node_info':{'name':'5bsd-native-worker','operating_system':'freebsd','internal_ip':'172.30.56.3','pod_cidr':'10.245.1.0/24'}}))
   argv=['pf','--phase','cni','--work',str(root/'cni'),'--worker',str(worker),'--key',str(key),'--ssh-port','25443',
         '--pf-result',str(pf/'result.json'),'--join-result',str(join)]
   with patch.object(sys,'argv',argv),patch.object(Path,'is_relative_to',rel),patch.object(subprocess,'run',fake):self.assertEqual(m.main(),0)
   self.assertIn(b'10.245.1.0/24',calls[-1]);self.assertEqual(len(calls),4)
   join_data=json.loads(join.read_text());join_data['worker_known_hosts_sha256']='0'*64;join.write_text(json.dumps(join_data))
   argv[argv.index(str(root/'cni'))]=str(root/'bad')
   with patch.object(sys,'argv',argv),patch.object(Path,'is_relative_to',rel),patch.object(subprocess,'run',fake),self.assertRaises(SystemExit):m.main()
   self.assertEqual(len(calls),4)

if __name__=='__main__':unittest.main()
