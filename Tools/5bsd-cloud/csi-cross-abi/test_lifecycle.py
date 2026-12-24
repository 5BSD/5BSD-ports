import copy,sys,tempfile,unittest
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parent.parent/'storage-recovery-owned'))
from lab_api import Journal
from lifecycle import run
from owned import OwnershipError
class Driver:
 def __init__(self):self.calls=[]
 def create(self,name):self.calls.append(name);return {'name':name,'volume_id':'351d66bb-eed5-11f1-8b90-525400550301'}
class API:
 def __init__(self):self.items={};self.value=None;self.replace=False;self.calls=[]
 def create(self,obj):
  obj=copy.deepcopy(obj);m=obj['metadata'];m['uid']='uid-'+str(len(self.items));key=(obj['kind'],m.get('namespace',''),m['name']);self.items[key]=obj;self.calls.append(key)
  if obj['kind']=='PersistentVolumeClaim':
   pv=self.items[('PersistentVolume','',obj['spec']['volumeName'])];pv['spec']['claimRef']={'uid':m['uid']};obj['status']={'phase':'Bound'}
  if obj['kind']=='Pod':
   obj['status']={'phase':'Succeeded','podIP':'10.245.1.55','containerStatuses':[{'name':'probe','state':{'terminated':{'exitCode':0}}}]};cmd=obj['spec']['containers'][0]['command']
   if cmd[1]=='write':self.value=cmd[-1]
  return copy.deepcopy(obj)
 def get(self,k,n,name):
  o=copy.deepcopy(self.items[k,n,name]);
  if self.replace and k=='Pod':o['metadata']['uid']='other'
  return o
 def logs(self,n,name):return self.value+'\n'
 def get_node(self,n):return {'metadata':{'uid':'c7732114-c4ed-470c-a2fd-e759255862be'},'spec':{'podCIDR':'10.245.1.0/24'},'status':{'addresses':[{'type':'InternalIP','address':'172.30.56.3'}]}}
 def get_optional(self,k,n,name):return copy.deepcopy(self.items.get((k,n,name)))
 def delete(self,k,n,name,options):
  assert options['preconditions']['uid']==self.items[k,n,name]['metadata']['uid'];del self.items[k,n,name]
class Verifier:
 def verify_worker(self):pass
 def __call__(self,item):return True
def binding():return {'cluster_uid':'cluster','node_uid':'node','worker_credentials':{'known_hosts':'k','id_ed25519':'i'}}
def verifier(e):return Verifier()
class Tests(unittest.TestCase):
 def test_retained_end_to_end_durable_journal(self):
  with tempfile.TemporaryDirectory() as d:
   j=Journal(Path(d)/'journal');a=API();driver=Driver();result=run(j,a,driver,'a'*24,binding,verifier);rows=j.records();j.close()
   self.assertEqual(result['result'],'PASS');self.assertTrue(result['retained']);self.assertEqual(len(a.calls),5);self.assertEqual([r['state'] for r in rows].count('pod-verified'),3);self.assertEqual(rows[-1]['state'],'workload-complete')
   self.assertEqual([x[0] for x in a.calls],['PersistentVolume','PersistentVolumeClaim','Pod','Pod','Pod'])
 def test_preflight_fails_before_any_mutation(self):
  with tempfile.TemporaryDirectory() as d:
   j=Journal(Path(d)/'journal');a=API();driver=Driver()
   with self.assertRaises(OwnershipError):run(j,a,driver,'a'*24,lambda:{},verifier)
   self.assertEqual(driver.calls,[]);self.assertEqual(a.calls,[]);j.close()
 def test_runtime_leak_fences_next_pod_and_pv_cleanup(self):
  class Leak(Verifier):
   def __call__(self,item):return False
  with tempfile.TemporaryDirectory() as d:
   j=Journal(Path(d)/'journal');a=API();driver=Driver();ticks=iter([0,1000,2000,3000])
   with self.assertRaises(OwnershipError):run(j,a,driver,'a'*24,binding,lambda e:Leak(),clock=lambda:next(ticks),sleep=lambda n:None)
   self.assertEqual(len(a.calls),3)
   self.assertIn(('PersistentVolume','',a.calls[0][2]),a.items)
   self.assertEqual(j.records()[-1]['state'],'delete-accepted');j.close()
 def test_replacement_fences_remaining_work(self):
  with tempfile.TemporaryDirectory() as d:
   j=Journal(Path(d)/'journal');a=API();a.replace=True;driver=Driver()
   with self.assertRaises(OwnershipError):run(j,a,driver,'a'*24,binding,verifier)
   self.assertEqual(len(a.calls),3);self.assertNotEqual(j.records()[-1]['state'],'workload-complete');j.close()
if __name__=='__main__':unittest.main()
