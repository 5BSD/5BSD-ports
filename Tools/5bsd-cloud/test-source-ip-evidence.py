import importlib.util
from pathlib import Path
import unittest
s=importlib.util.spec_from_file_location('source_ip',Path(__file__).with_name('source-ip-evidence.py'))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class SourceIP(unittest.TestCase):
 def test_receiving_pod_observes_client_pod_ip(self):
  t='a'*32
  log='probe serving os=freebsd uid=0 port=8080\nrequest path=/'+t+' peer=10.245.1.9:42422\n'
  self.assertEqual(m.verify_receiver_source(log,t,'10.245.1.9')['result'],'RECEIVER_SOURCE_MATCH')
  for bad in (log.replace('10.245.1.9','172.30.56.2'),log+log,log.replace(t,'b'*32),log.replace(':42422',':0')):
   with self.subTest(bad=bad),self.assertRaises(ValueError):m.verify_receiver_source(bad,t,'10.245.1.9')
 def test_reciprocal_receivers_check_each_source_independently(self):
  linux_token='a'*32; bsd_token='b'*32
  bsd_logs='request path=/'+linux_token+' peer=10.245.1.9:42422\n'
  linux_logs='request path=/'+bsd_token+' peer=10.245.2.9:42423\n'
  self.assertEqual(m.verify_receiver_source(bsd_logs,linux_token,'10.245.1.9')['result'],'RECEIVER_SOURCE_MATCH')
  self.assertEqual(m.verify_receiver_source(linux_logs,bsd_token,'10.245.2.9')['result'],'RECEIVER_SOURCE_MATCH')
  with self.assertRaises(ValueError):m.verify_receiver_source(linux_logs.replace('10.245.2.9','172.30.56.3'),bsd_token,'10.245.2.9')
 def test_rejects_untrusted_token_format(self):
  for t in ('/bad','a'*31,'A'*32):
   with self.subTest(t=t),self.assertRaises(ValueError):m.verify_receiver_source('',t,'10.245.1.9')
if __name__=='__main__':unittest.main()
