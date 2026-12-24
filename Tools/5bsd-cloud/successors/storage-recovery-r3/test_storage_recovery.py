import ast,copy,json,unittest
from pathlib import Path
from storage_recovery_evidence import identity,is_ready,check_restart,resume_prior,load_resume,EvidenceError

def pod(cid='a',count=0):
 return {'metadata':{'uid':'pod-uid'},'spec':{'nodeName':'worker','containers':[{'name':'probe'}]},'status':{'conditions':[{'type':'Ready','status':'True'}],'containerStatuses':[{'name':'probe','containerID':'cri-o://'+cid*64,'restartCount':count,'ready':True,'state':{'running':{}},'lastState':{'terminated':{'containerID':'cri-o://'+'a'*64}}}]}}
class Restart(unittest.TestCase):
 def setUp(self):self.old=identity(pod());self.new=pod('b',1)
 def test_genuine(self):self.assertTrue(check_restart(self.new,self.old))
 def test_same_instance_not_restart(self):self.assertFalse(check_restart(pod(),self.old))
 def test_replacement_uid(self):
  self.new['metadata']['uid']='replacement'
  with self.assertRaises(EvidenceError):check_restart(self.new,self.old)
 def test_node_or_container_change(self):
  for key in ['nodeName','containers']:
   x=copy.deepcopy(self.new);x['spec'][key]='elsewhere' if key=='nodeName' else [{'name':'other'}]
   with self.assertRaises(EvidenceError):check_restart(x,self.old)
 def test_missing_empty_malformed_ids(self):
  for value in ['b'*64,'containerd://'+'b'*64,'cri-o://'+'b'*63]:
   x=copy.deepcopy(self.new);x['status']['containerStatuses'][0]['containerID']=value
   with self.assertRaises(EvidenceError):check_restart(x,self.old)
 def test_unavailable_status_pending(self):
  for states in [None,[],[dict(self.new['status']['containerStatuses'][0],containerID=None)],[dict(self.new['status']['containerStatuses'][0],containerID='')]]:
   x=copy.deepcopy(self.new);x['status']['containerStatuses']=states
   self.assertFalse(check_restart(x,self.old))
   x['metadata']['uid']='replacement'
   with self.assertRaises(EvidenceError):check_restart(x,self.old)
 def test_unavailable_id_contradictions(self):
  for change in [dict(name='other'),dict(restartCount=2),dict(restartCount=True)]:
   x=copy.deepcopy(self.new);x['status']['containerStatuses'][0]['containerID']='';x['status']['containerStatuses'][0].update(change)
   with self.assertRaises(EvidenceError):check_restart(x,self.old)
 def test_prior_restart_stale_predecessor_while_id_unavailable(self):
  initial=pod('a',3);initial['status']['containerStatuses'][0]['lastState']['terminated']['containerID']='cri-o://'+'c'*64
  old=identity(initial);pending=copy.deepcopy(initial);pending['status']['containerStatuses'][0]['containerID']=''
  self.assertFalse(check_restart(pending,old))
  replacement=pod('b',4);self.assertTrue(check_restart(replacement,old))
  replacement['status']['containerStatuses'][0]['lastState']['terminated']['containerID']='cri-o://'+'c'*64
  with self.assertRaises(EvidenceError):check_restart(replacement,old)
 def test_counts(self):
  for value in [-1,0,2,True,'1',None]:
   x=copy.deepcopy(self.new);x['status']['containerStatuses'][0]['restartCount']=value
   with self.assertRaises(EvidenceError):check_restart(x,self.old)
 def test_wrong_or_missing_predecessor(self):
  for value in [{},{'terminated':{}},{'terminated':{'containerID':'cri-o://'+'c'*64}},{'terminated':{'containerID':'a'*64}}]:
   x=copy.deepcopy(self.new);x['status']['containerStatuses'][0]['lastState']=value
   with self.assertRaises(EvidenceError):check_restart(x,self.old)
 def test_other_container_restart(self):
  self.new['status']['containerStatuses'].append(dict(self.new['status']['containerStatuses'][0],name='sidecar'))
  with self.assertRaises(EvidenceError):check_restart(self.new,self.old)
 def test_not_ready(self):
  self.new['status']['containerStatuses'][0]['ready']=False
  self.assertFalse(check_restart(self.new,self.old))
 def test_resume(self):
  intent=dict(self.old,name='native-storage-stop-intent',value='retained-'+'d'*32+'-native')
  previous=dict(evidence_format=2,cases=[intent]);old,recovered=resume_prior(previous,'native-storage',self.new)
  self.assertTrue(recovered);self.assertEqual(old,intent)
  old,recovered=resume_prior(previous,'native-storage',pod());self.assertFalse(recovered)
 def test_resume_missing_ambiguous_legacy(self):
  intent=dict(self.old,name='native-storage-stop-intent',value='retained-'+'d'*32+'-native')
  for previous in [{},{'evidence_format':2,'cases':[]},{'evidence_format':2,'cases':[intent,intent]}]:
   with self.assertRaises(EvidenceError):resume_prior(previous,'native-storage',self.new)
  for key in self.old:
   bad=dict(intent);del bad[key]
   with self.assertRaises(EvidenceError):resume_prior(dict(evidence_format=2,cases=[bad]),'native-storage',self.new)
 def test_resume_wrong_data_and_uid(self):
  for changes in [dict(value='retained-native'),dict(podUID='different')]:
   intent=dict(self.old,name='native-storage-stop-intent',value='retained-'+'d'*32+'-native');intent.update(changes)
   with self.assertRaises(EvidenceError):resume_prior(dict(evidence_format=2,cases=[intent]),'native-storage',self.new)
 def test_resume_external_pin(self):
  import tempfile,hashlib
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'prior.json';raw=b'{"evidence_format":2,"cases":[]}'
   path.write_bytes(raw);pin=hashlib.sha256(raw).hexdigest()
   self.assertEqual(load_resume(path,pin)['evidence_format'],2)
   path.write_bytes(raw.replace(b'[]',b'[{}]'))
   with self.assertRaises(EvidenceError):load_resume(path,pin)
 def test_runner_acceptance_survives_optimization(self):
  tree=ast.parse(Path(__file__).with_name('check-storage-recovery.py').read_text())
  self.assertFalse(any(isinstance(n,ast.Assert) for n in ast.walk(tree)))
if __name__=='__main__':unittest.main()
