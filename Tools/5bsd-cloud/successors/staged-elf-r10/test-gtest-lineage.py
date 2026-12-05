from pathlib import Path
import tempfile,unittest,json,importlib.util
import hashlib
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
 def reused_fixture(self):
  prior_root=self.stage/'prior';prior_root.mkdir();(prior_root/'usr/tests').mkdir(parents=True)
  (prior_root/'usr/tests/example').write_bytes(b'previously audited GoogleTest executable')
  raw_old=Path(self.proof['stage_path']).parent/'raw-stage.json'
  old=json.loads(raw_old.read_text());old['world_root']=str(prior_root);raw_old.write_text(json.dumps(old))
  old_stage=json.loads(Path(self.proof['stage_path']).read_text());old_stage['stage_result_sha256']=g.digest(raw_old.read_bytes());Path(self.proof['stage_path']).write_text(json.dumps(old_stage));self.proof['stage_sha256']=g.digest(Path(self.proof['stage_path']).read_bytes())
  prior_proof=self.root/'prior-proof.json';prior_proof.write_text(json.dumps(self.proof))
  current=self.root/'current';current.mkdir();(current/'usr/tests').mkdir(parents=True)
  (current/'usr/tests/example').write_bytes((prior_root/'usr/tests/example').read_bytes())
  world=current/'world';world.mkdir();world_result=world/'result.json';world_doc=dict(result='BUILD_PASS_NOT_BOOTED',kind='world',source_stable=True)
  world_result.write_text(json.dumps(world_doc));world_sha=g.digest(world_result.read_bytes())
  raw=current/'raw-stage.json';raw.write_text(json.dumps(dict(result='STAGED_NOT_AUDITED',world_build=str(world),world_root=str(current))))
  stage=current/'stage.json';stage.write_text(json.dumps(dict(result='STAGE_WRAPPER_PASS',inputs_sha256={str(world_result):world_sha},stage_result_path=str(raw),stage_result_sha256=g.digest(raw.read_bytes()))))
  proof=dict(mode='reuse-identical-tested-payload',prior_proof_path=str(prior_proof),prior_proof_sha256=g.digest(prior_proof.read_bytes()),stage_path=str(stage),stage_sha256=g.digest(stage.read_bytes()),stage_root=str(current))
  return proof,current
 def test_reused_identical_payload(self):
  proof,root=self.reused_fixture();result=g.verify_reused_evidence(proof,root,['example'])
  self.assertEqual(result['programs_sha256']['example'],g.digest(b'previously audited GoogleTest executable'))
 def test_reused_payload_difference_rejected(self):
  proof,root=self.reused_fixture();(root/'usr/tests/example').write_bytes(b'different');
  with self.assertRaisesRegex(ValueError,'differs'):g.verify_reused_evidence(proof,root,['example'])
 def test_reused_world_receipt_must_be_stable(self):
  proof,root=self.reused_fixture();stage=json.loads(Path(proof['stage_path']).read_text());raw=Path(stage['stage_result_path']);d=json.loads(raw.read_text());world=Path(d['world_build'])/'result.json';w=json.loads(world.read_text());w['source_stable']=False;world.write_text(json.dumps(w));stage['inputs_sha256'][str(world)]=g.digest(world.read_bytes());Path(proof['stage_path']).write_text(json.dumps(stage));proof['stage_sha256']=g.digest(Path(proof['stage_path']).read_bytes())
  with self.assertRaisesRegex(ValueError,'stable build pass'):g.verify_reused_evidence(proof,root,['example'])
if __name__=='__main__':unittest.main()
