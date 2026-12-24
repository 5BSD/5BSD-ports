import json,unittest
from preflight import verify,CLUSTER,NODE_UID,BASELINE,IMAGES,NODE
class API:
 expected_uid=CLUSTER
 control={'endpoint':'127.0.0.1:25441','user':'root','kubeconfig':'/usr/local/etc/kubernetes/admin.conf','sudo':False}
 binding={'known_hosts':'0f687db422c5d2600bc558b60ede7029f8d33ffd9b1bc0cdcc6eb5f34baf9e54','id_ed25519':'9df1c7b98f11b90c2a14bb086e6d7c648a4d7ad8ccf35fe35e073fac7157c047'}
 def authenticate(self):pass
 def get_node(self,n):return {'metadata':{'uid':NODE_UID},'spec':{'podCIDR':'10.245.1.0/24'},'status':{'conditions':[{'type':'Ready','status':'True'}],'addresses':[{'type':'InternalIP','address':'172.30.56.3'}]}}
 def request(self,*a):return {'spec':{'drivers':[{'name':'hostpath.csi.k8s.io','nodeID':NODE}]}}
 def get(self,k,n,name):return {'metadata':{'uid':BASELINE[name]},'spec':{'nodeName':NODE},'status':{'phase':'Running'}}
class Tests(unittest.TestCase):
 def test_identity_and_images(self):
  api=API();binding={'known_hosts':'991987f0c4320ffac76447e1b12e461c62b2b8a87f1984776c3bf5b70ece914b','id_ed25519':api.binding['id_ed25519']}
  def worker(cmd):
   if cmd[0]=='sh':return NODE+'\n24d1a9c8-f76d-46b0-9efb-4d5ab74368ab\n'
   osname,img,digest=next(x for x in IMAGES if x[1]==cmd[-1]);return json.dumps({'status':{'id':img,'repoDigests':[digest]},'info':{'imageSpec':{'os':osname,'architecture':'amd64','config':{'Cmd':['/probe','serve']}}}})
  self.assertEqual(verify(api,worker,lambda:{'result':'PASS'},binding)['node_uid'],NODE_UID)
  with self.assertRaises(RuntimeError):verify(api,worker,lambda:{'result':'FAIL'},binding)
  with self.assertRaises(RuntimeError):verify(api,worker,lambda:{'result':'PASS'},dict(binding,known_hosts='wrong'))
if __name__=='__main__':unittest.main()
