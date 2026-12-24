from pathlib import Path
import tempfile,unittest,json,importlib.util
import gtest_build_evidence as g
s=importlib.util.spec_from_file_location('fixture',Path(__file__).with_name('test-gtest-evidence.py'));f=importlib.util.module_from_spec(s);s.loader.exec_module(f)
class Lineage(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);self.root=Path(self.t.name);self.stage=self.root/'worldstage';self.stage.mkdir();self.proof=f.fixture_proof(self.root/'proof',self.stage,['example']);self.e=json.loads(Path(self.proof['path']).read_text())
 def verify(self):return g.verify_evidence(self.e,self.proof['stage_path'],self.proof['stage_sha256'],self.stage,['example'])
 def test_positive(self):self.verify()
 def test_config_changed(self):
  next(iter(self.e['configs_sha256']));Path(next(iter(self.e['configs_sha256']))).write_text('CFLAGS=-g')
  with self.assertRaisesRegex(ValueError,'hash'):self.verify()
 def test_evidence_changed(self):
  self.e['programs']['example']['compile'][0]['command']+=' -g'
  with self.assertRaisesRegex(ValueError,'differs'):self.verify()
 def test_stage_wrong_world(self):
  sp=Path(self.proof['stage_path']);stage=json.loads(sp.read_text());stage['inputs_sha256']={};sp.write_text(json.dumps(stage));self.proof['stage_sha256']=g.digest(sp.read_bytes())
  with self.assertRaisesRegex(ValueError,'not bound'):self.verify()
 def test_stage_wrong_root(self):
  sp=Path(self.proof['stage_path']);stage=json.loads(sp.read_text());raw=Path(stage['stage_result_path']);d=json.loads(raw.read_text());d['world_root']='/elsewhere';raw.write_text(json.dumps(d));stage['stage_result_sha256']=g.digest(raw.read_bytes());sp.write_text(json.dumps(stage));self.proof['stage_sha256']=g.digest(sp.read_bytes())
  with self.assertRaisesRegex(ValueError,'root mismatch'):self.verify()
if __name__=='__main__':unittest.main()
