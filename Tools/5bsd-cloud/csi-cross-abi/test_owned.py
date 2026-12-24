import unittest
from owned import create_volume,create_object,delete_object,OwnershipError
class Journal:
 def __init__(self): self.rows=[]
 def append(self,x): self.rows.append(x.copy())
class Driver:
 def __init__(self): self.calls=[]
 def create(self,n): self.calls.append(n);return {'name':n,'volume_id':'351d66bb-eed5-11f1-8b90-525400550301'}
class API:
 def __init__(self):self.items={};self.deleted=[]
 def create(self,x):
  import copy
  x=copy.deepcopy(x);x['metadata']['uid']='uid-1';self.items[(x['kind'],x['metadata'].get('namespace',''),x['metadata']['name'])]=x;return x
 def get(self,k,n,name):return self.items[(k,n,name)]
 def delete(self,k,n,name,options):self.deleted.append(options)
class Tests(unittest.TestCase):
 def test_volume_intent_then_receipt_and_retain(self):
  j=Journal();d=Driver();plan=create_volume(j,d,'a'*24);self.assertEqual([x['state'] for x in j.rows],['volume-create-intent','volume-created']);self.assertTrue(j.rows[-1]['retained']);self.assertEqual(plan[0]['spec']['csi']['volumeHandle'],j.rows[-1]['volume_id'])
 def test_failed_volume_call_preserves_intent(self):
  class Failed:
   def create(self,n):raise OSError('lost reply')
  j=Journal()
  with self.assertRaises(OSError):create_volume(j,Failed(),'a'*24)
  self.assertEqual([r['state'] for r in j.rows],['volume-create-intent'])
 def test_uid_precondition_and_replacement(self):
  j=Journal();a=API();pv=create_volume(Journal(),Driver(),'a'*24)[0];r=create_object(j,a,pv,'a'*24)
  a.items[('PersistentVolume','',pv['metadata']['name'])]['metadata']['uid']='replacement'
  with self.assertRaises(OwnershipError):delete_object(j,a,r)
  self.assertEqual(a.deleted,[])
  a.items[('PersistentVolume','',pv['metadata']['name'])]['metadata']['uid']='uid-1';delete_object(j,a,r)
  self.assertEqual(a.deleted[0]['preconditions']['uid'],'uid-1');self.assertEqual(j.rows[-1]['state'],'delete-accepted')
 def test_failed_create_preserves_intent(self):
  class Failed:
   def create(self,x):raise OSError('lost reply')
  j=Journal();pv=create_volume(Journal(),Driver(),'a'*24)[0]
  with self.assertRaises(OSError):create_object(j,Failed(),pv,'a'*24)
  self.assertEqual([r['state'] for r in j.rows],['creating'])
if __name__=='__main__':unittest.main()
