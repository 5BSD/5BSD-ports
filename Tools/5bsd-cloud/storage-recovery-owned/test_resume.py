import copy,pathlib,tempfile,unittest
import lab_api,ownership
from test_ownership import API

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.path=pathlib.Path(self.tmp.name)/'journal';self.api=API();self.api.expected_uid='cluster-a';self.api.binding={'known_hosts':'hash1','id_ed25519':'hash2'};self.obj={'kind':'ConfigMap','metadata':{'name':'fixture','namespace':'test'}}
 def tearDown(self):self.tmp.cleanup()
 def test_create_resume_delete_and_resume(self):
  j=lab_api.Journal(self.path);owned=ownership.begin(j,'cluster-a',[self.obj],self.api,'token');j.close()
  j=lab_api.Journal(self.path,resume=True);self.assertEqual(ownership.resume(j,'cluster-a',self.api),owned);ownership.cleanup(j,self.api,owned[0]);
  with self.assertRaisesRegex(ownership.OwnershipError,'accepted deletion'):ownership.resume(j,'cluster-a',self.api)
  j.close()
 def test_create_crash_is_not_adopted(self):
  j=lab_api.Journal(self.path);self.api.fail=True
  with self.assertRaises(RuntimeError):ownership.begin(j,'cluster-a',[self.obj],self.api,'token')
  j.close();j=lab_api.Journal(self.path,resume=True)
  with self.assertRaisesRegex(ownership.OwnershipError,'ambiguous'):ownership.resume(j,'cluster-a',self.api)
  j.close()
 def test_replacement_and_wrong_cluster_refused(self):
  j=lab_api.Journal(self.path);ownership.begin(j,'cluster-a',[self.obj],self.api,'token');j.close();j=lab_api.Journal(self.path,resume=True)
  with self.assertRaises(ownership.OwnershipError):ownership.resume(j,'other',self.api)
  self.api.objects[('ConfigMap','test','fixture')]['metadata']['uid']='replacement'
  with self.assertRaises(ownership.OwnershipError):ownership.resume(j,'cluster-a',self.api)
  j.close()
 def test_workload_completion_without_intent_fails_closed(self):
  j=lab_api.Journal(self.path);owned=ownership.begin(j,'cluster-a',[self.obj],self.api,'token')[0];j.append({'state':'workload-plan','sha256':'a'*64});j.append({'state':'workload-verified','uid':owned['uid'],'old_container_id':'old','new_container_id':'new','value':'v','runtime':{}})
  with self.assertRaisesRegex(ownership.OwnershipError,'invalid workload completion'):ownership.resume(j,'cluster-a',self.api)
  j.close()
 def test_duplicate_json_key_fails_closed(self):
  j=lab_api.Journal(self.path);j.close()
  with open(self.path,'wb') as f:f.write(b'{"state":"header","state":"created"}\n')
  j=lab_api.Journal(self.path,resume=True)
  with self.assertRaisesRegex(RuntimeError,'corrupt'):j.records()
  j.close()
 def test_partial_journal_fails_closed(self):
  j=lab_api.Journal(self.path);j.append({'state':'header'});j.close()
  with open(self.path,'ab') as f:f.write(b'{')
  j=lab_api.Journal(self.path,resume=True)
  with self.assertRaisesRegex(RuntimeError,'incomplete'):j.records()
  j.close()
if __name__=='__main__':unittest.main()
