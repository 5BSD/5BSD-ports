import json,pathlib,tempfile,unittest
import run_r16_storage_lab as runner

class Tests(unittest.TestCase):
 def test_unique_names_keep_internal_references_and_template(self):
  template=json.loads(runner.FIXTURE.read_text());original=json.dumps(template,sort_keys=True)
  a=runner.new_fixture(template);b=runner.new_fixture(template)
  names=lambda x:[o['metadata']['name'] for o in x['objects']]
  self.assertFalse(set(names(a))&set(names(b)));self.assertEqual(json.dumps(template,sort_keys=True),original)
  for pod in a['objects'][1:]:
   self.assertEqual(pod['spec']['volumes'][1]['configMap']['name'],a['objects'][0]['metadata']['name'])
   self.assertIn(pod['metadata']['name'],a['runtime_expectations'])
 def test_evidence_write_is_exclusive(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d)/'record';runner.write_synced(p,'first')
   with self.assertRaises(FileExistsError):runner.write_synced(p,'second')
   self.assertEqual(p.read_text(),'first')
if __name__=='__main__':unittest.main()
