import importlib.util,json,os,shutil,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
R=Path(__file__).parent

def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
q=load('q',R/'qualify-pf-conditional-lab.py');s=load('s',R/'stage-matching-build.py')
NAMES=('src.conf','make.conf','src-env.conf')
class Origin(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
  self.original=self.root/'original';self.world=self.root/'recovered';self.original.mkdir();self.world.mkdir()
  command=['frontend','world'];argv=['make','buildworld'];self.pins={}
  for name,flag,var in zip(NAMES,['--src-conf','--make-conf','--src-env-conf'],['SRCCONF','__MAKE_CONF','SRC_ENV_CONF']):
   path=self.original/name;path.write_text('WITH_TESTS=yes\n' if name=='src.conf' else '');self.pins[str(path)]=q.digest(path)
   (self.world/name).write_bytes(path.read_bytes());command.extend([flag,str(path)]);argv.append(var+'='+str(path))
  self.attempt={'command':command,'inputs_sha256':dict(self.pins)}
  q.save(self.original/'build-attempt.json',self.attempt)
  (self.original/'frontend-plan.jsonl').write_text(json.dumps({'record':'step','argv':argv})+'\n')
  for n in ['build-attempt.json','frontend-plan.jsonl']:self.pins[str(self.original/n)]=q.digest(self.original/n)
  self.proof=dict(result='RECOVERED_WORLD_COMPLETION_NOT_BOOTED',kind='world',original_build=str(self.original),inputs_sha256=self.pins)
  self.save()
 def save(self):q.save(self.world/'result.json',self.proof)
 def test_original_paths_without_timestamp_edits(self):
  before={str(p):p.stat().st_mtime_ns for d in [self.original,self.world] for p in d.iterdir()}
  result=q.stage_configuration_origin(self.world,self.proof);self.assertEqual(result['origin'],str(self.original))
  self.assertEqual(before,{str(p):p.stat().st_mtime_ns for d in [self.original,self.world] for p in d.iterdir()})
  self.assertEqual(q.stage_environment(Path(result['origin']))['SRCCONF'],str(self.original/'src.conf'))
 def test_normal_world_keeps_own_paths(self):
  self.proof=dict(result='BUILD_PASS_NOT_BOOTED',kind='world',inputs_sha256={str(self.world/n):q.digest(self.world/n) for n in NAMES});self.save()
  self.assertEqual(q.stage_configuration_origin(self.world,self.proof)['origin'],str(self.world))
 def test_original_drift(self):
  (self.original/'src.conf').write_text('changed')
  with self.assertRaises(ValueError):q.stage_configuration_origin(self.world,self.proof)
 def test_copy_drift(self):
  (self.world/'src.conf').write_text('changed')
  with self.assertRaises(ValueError):q.stage_configuration_origin(self.world,self.proof)
 def test_missing_pin(self):
  del self.pins[str(self.original/'make.conf')];self.save()
  with self.assertRaises(ValueError):q.stage_configuration_origin(self.world,self.proof)
 def test_same_bytes_foreign_origin(self):
  foreign=self.root/'foreign';shutil.copytree(self.original,foreign);self.proof['original_build']=str(foreign);self.save()
  with self.assertRaises(ValueError):q.stage_configuration_origin(self.world,self.proof)
 def test_symlink_config(self):
  path=self.original/'src.conf';value=path.read_bytes();path.unlink();other=self.root/'elsewhere';other.write_bytes(value);path.symlink_to(other)
  with self.assertRaises(ValueError):q.stage_configuration_origin(self.world,self.proof)
 def test_wrong_command_or_plan_even_rehashed(self):
  for target in ['build-attempt.json','frontend-plan.jsonl']:
   path=self.original/target;old=path.read_bytes();path.write_bytes(old.replace(str(self.original/'src.conf').encode(),b'/different/src.conf'))
   self.pins[str(path)]=q.digest(path);self.save()
   with self.assertRaises(ValueError):q.stage_configuration_origin(self.world,self.proof)
   path.write_bytes(old);self.pins[str(path)]=q.digest(path);self.save()
 def test_consumed_proof_mismatch(self):
  q.save(self.world/'result.json',dict(self.proof,kind='kernel'))
  with self.assertRaises(ValueError):q.stage_configuration_origin(self.world,self.proof)
 def reader(self):
  receipt=self.root/'origin.json';q.save(receipt,q.stage_configuration_origin(self.world,self.proof))
  return s.configuration_reader(R/'qualify-pf-conditional-lab.py',q.digest(R/'qualify-pf-conditional-lab.py'),receipt,q.digest(receipt),self.world)
 def test_stager_repeats_origin_and_rejects_later_drift(self):
  with patch.dict(os.environ,q.stage_environment(self.original),clear=True):
   recheck=self.reader();self.assertEqual(recheck()['origin'],str(self.original));(self.original/'src.conf').write_text('changed')
   with self.assertRaises(ValueError):recheck()
 def test_stager_rejects_copy_paths_even_same_bytes(self):
  with patch.dict(os.environ,q.stage_environment(self.world),clear=True):
   with self.assertRaisesRegex(ValueError,'environment'):self.reader()
 def test_bad_external_qualifier_pin(self):
  receipt=self.root/'origin.json';q.save(receipt,q.stage_configuration_origin(self.world,self.proof))
  with self.assertRaisesRegex(ValueError,'pin mismatch'):s.configuration_reader(R/'qualify-pf-conditional-lab.py','0'*64,receipt,q.digest(receipt),self.world)
if __name__=='__main__':unittest.main(verbosity=2)
