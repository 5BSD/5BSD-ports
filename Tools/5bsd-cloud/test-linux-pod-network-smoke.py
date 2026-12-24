import copy,importlib.util,json
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location('network',Path(__file__).with_name('linux-pod-network-smoke.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Tests(unittest.TestCase):
 def test_delete_requires_exact_uid(self):
  self.assertEqual(m.delete_options('owned-uid')['preconditions'],{'uid':'owned-uid'})
  with self.assertRaises(RuntimeError):m.delete_options('')
 def test_real_udp_observations_and_corruption(self):
  report=json.loads(Path(__file__).with_name('linux-network-observations-fixture.json').read_text())
  for check in report['checks']:
   source=report['pods'][check['source']]['ip'];target=report['pods'][check['destination']]['ip'];phase='direct-'+check['source']+check['destination']
   m.verify_udp(check['udp'],source,target,check['destination'],phase)
   for index,key,value in [(0,'source',['192.0.2.1',41013]),(0,'peer',[target,1]),(0,'tag','wrong'),(0,'phase','wrong'),(1,'failures',1)]:
    corrupt=copy.deepcopy(check['udp']);corrupt[index][key]=value
    with self.subTest(key=key), self.assertRaises(RuntimeError):m.verify_udp(corrupt,source,target,check['destination'],phase)
 def test_rejects_unpinned_image_and_remote_runtime(self):
  args=['--node','node','--pod-cidr','10.244.0.0/24','--crictl','/tmp/crictl','--runtime-endpoint','unix:///run/containerd/containerd.sock','--image','test/image@sha256:'+'a'*64,'--lease-dir','/tmp/leases','--binary-sha256','b'*64]
  self.assertEqual(m.parse_args(args).node,'node')
  for field,value in [('--image','test/image:latest'),('--runtime-endpoint','tcp://127.0.0.1:1234'),('--binary-sha256','bad')]:
   changed=args.copy();changed[changed.index(field)+1]=value
   with self.subTest(field=field),self.assertRaises(SystemExit):m.parse_args(changed)
if __name__=='__main__':unittest.main()
