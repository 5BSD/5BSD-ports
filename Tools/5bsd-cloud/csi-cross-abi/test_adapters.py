import unittest
from adapters import ClusterAPI,CSICreate
class Stub(ClusterAPI):
 def __init__(self):self.calls=[];self.expected_uid='cluster';self.kubeconfig='/k';self.sudo=False
 def authenticate(self):self.calls.append(('auth',))
 def request(self,*args):self.calls.append(args);return {'ok':True}
class Tests(unittest.TestCase):
 def test_paths_and_create_authentication(self):
  a=Stub();self.assertEqual(a.path('PersistentVolume','','csi-cross-a'),'/api/v1/persistentvolumes/csi-cross-a')
  self.assertEqual(a.path('PersistentVolumeClaim','default','csi-cross-a'),'/api/v1/namespaces/default/persistentvolumeclaims/csi-cross-a')
  a.create({'kind':'PersistentVolume','metadata':{'name':'csi-cross-a'}})
  self.assertEqual(a.calls[0],('auth',));self.assertEqual(a.calls[1][1],'/api/v1/persistentvolumes')
  with self.assertRaises(ValueError):a.path('PersistentVolume','default','a')
  with self.assertRaises(ValueError):a.path('Pod','other','a')
  with self.assertRaises(ValueError):a.path('Pod','default','../x')
 def test_invalid_driver_name_never_ssh(self):
  d=CSICreate('/none','/none',{})
  with self.assertRaises(ValueError):d.create('csi-cross-../../x')
if __name__=='__main__':unittest.main()
