import unittest
import native_dns_owned as n

class Tests(unittest.TestCase):
 def setUp(self):
  self.token='0123456789abcdef01234567'; self.args=('kube-system',self.token,'worker.example','repo/native@sha256:'+'a'*64,'coredns')
 def test_objects_owned_no_shared_dns(self):
  cfg,pod,svc,dns_svc=n.make_objects(*self.args)
  self.assertEqual(svc['spec']['selector'],{n.TOKEN_LABEL:self.token})
  self.assertNotIn('k8s-app',svc['spec']['selector'])
  self.assertEqual({p['protocol'] for p in dns_svc['spec']['ports']},{'TCP','UDP'})
  self.assertNotEqual(svc['metadata']['name'],dns_svc['metadata']['name'])
  self.assertEqual(pod['spec']['nodeName'],'worker.example')
  self.assertEqual(pod['spec']['containers'][0]['imagePullPolicy'],'Never')
  self.assertIn('kubernetes cluster.local',cfg['data']['Corefile'])
  self.assertEqual({p['protocol'] for p in pod['spec']['containers'][0]['ports']},{'TCP','UDP'})
 def test_fail_closed_identity_and_precondition(self):
  obj={'metadata':{'name':'a','namespace':'ns','uid':'u1','labels':{n.TOKEN_LABEL:self.token}}}
  self.assertEqual(n.recover_create(lambda:obj,'a','ns',self.token),'u1')
  for field,value in [('uid',''),('name','replacement'),('namespace','other')]:
   changed={'metadata':dict(obj['metadata'],**{field:value})}
   with self.assertRaises(ValueError):n.owned_uid(changed,'a','ns',self.token)
  with self.assertRaises(ValueError):n.owned_uid(obj,'a','ns','wrong')
  self.assertEqual(n.delete_options('u1')['preconditions'],{'uid':'u1'})
  with self.assertRaises(ValueError):n.delete_options('')
 def test_reject_unpinned_or_invalid_token(self):
  with self.assertRaises(ValueError):n.make_objects('ns','abc','node','image','coredns')
  with self.assertRaises(ValueError):n.make_objects('ns',self.token,'node','image:latest','coredns')
if __name__=='__main__':unittest.main()
