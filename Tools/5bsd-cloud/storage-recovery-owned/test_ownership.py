import copy, unittest
import ownership as o

class API:
 def __init__(self):self.objects={};self.deletes=[];self.fail=False;self.control={'endpoint':'127.0.0.1:22240','user':'tester','kubeconfig':'/etc/kubernetes/admin.conf','sudo':True}
 def create(self,obj):
  key=(obj['kind'],obj['metadata']['namespace'],obj['metadata']['name'])
  if key in self.objects:raise RuntimeError('AlreadyExists')
  value=copy.deepcopy(obj);value['metadata']['uid']='uid-1';self.objects[key]=value
  if self.fail:raise RuntimeError('lost reply')
  return copy.deepcopy(value)
 def get(self,*key):return copy.deepcopy(self.objects[key])
 def delete(self,*args):self.deletes.append(args);return {}

class Tests(unittest.TestCase):
 def setUp(self):
  self.api=API();self.records=[];self.obj={'kind':'Pod','metadata':{'name':'fixture','namespace':'cloud-test'}}
 def persist(self,x):self.records.append(copy.deepcopy(x))
 def test_existing_is_not_modified(self):
  self.api.create(self.obj);before=copy.deepcopy(self.api.objects)
  with self.assertRaisesRegex(RuntimeError,'AlreadyExists'):o.create_owned(self.api,[self.obj],self.persist,'token')
  self.assertEqual(before,self.api.objects);self.assertEqual(self.records[-1]['state'],'creating')
 def test_success_and_conditional_delete(self):
  owned=o.create_owned(self.api,[self.obj],self.persist,'token')[0];o.delete_owned(self.api,owned)
  self.assertEqual(self.api.deletes[0][-1]['preconditions'],{'uid':'uid-1'})
 def test_replaced_object_not_deleted(self):
  owned=o.create_owned(self.api,[self.obj],self.persist,'token')[0];self.api.objects[('Pod','cloud-test','fixture')]['metadata']['uid']='other'
  with self.assertRaises(o.OwnershipError):o.delete_owned(self.api,owned)
  self.assertFalse(self.api.deletes)
 def test_lost_reply_preserves_ambiguous_intent(self):
  self.api.fail=True
  with self.assertRaisesRegex(RuntimeError,'lost reply'):o.create_owned(self.api,[self.obj],self.persist,'token')
  self.assertEqual(self.records[-1]['state'],'creating');self.assertNotIn('uid',self.records[-1]);self.assertFalse(self.api.deletes)
if __name__=='__main__':unittest.main()
