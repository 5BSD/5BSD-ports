import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import qualification_lineage as l

class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  self.pred=self.root/'old.py';self.pred.write_text('X=1\n')
  self.new=self.root/'new.py';self.new.write_text('X=2\n')
  (self.root/'stage-matching-build.py').write_text('stager')
  self.snapshot={'result':'SOURCE_SNAPSHOT','tool_sha256':l.digest(self.pred),'source':{'state':'fixed'},'qualification_features':['rdom']}
  self.sp=self.root/'snapshot.json';self.sp.write_text(json.dumps(self.snapshot))
  self.world=self.root/'world';self.kernel=self.root/'kernel'
  self.proofs={}
  for kind,d in [('world',self.world),('kernel',self.kernel)]:
   d.mkdir();run=self.root/(kind+'-run');run.mkdir()
   (run/'status').write_text('complete');(run/'step').write_text('compiled')
   for n in ('src.conf','make.conf','src-env.conf'):(d/n).write_text('same')
   (d/'frontend.log').write_text(kind);(d/'exit-status').write_text('0\n')
   proof={'kind':kind,'frontend_run':str(run),'inputs_sha256':{str(self.pred):l.digest(self.pred)},
          'frontend_status_sha256':l.digest(run/'status'),'frontend_step_sha256':l.digest(run/'step')}
   (d/'result.json').write_text(json.dumps(proof));self.proofs[kind]=proof
  self.old=Mock(unsafe=True)
  self.old.validate_build_receipt.side_effect=lambda path,kind,snapshot:self.proofs[kind]
  self.old.frontend_completion.side_effect=lambda text,kind:(Path(self.proofs[kind]['frontend_run']),Path(self.proofs[kind]['frontend_run'])/'step')
  self.old.source_state.return_value=self.snapshot['source']
  self.old.assert_stable.side_effect=lambda snap,observed:None if snap['source']==observed else (_ for _ in ()).throw(ValueError('source drift'))
  self.mock=patch.object(l,'load_pinned',return_value=self.old);self.mock.start();self.addCleanup(self.mock.stop)
  self.tp=self.root/'transition.json'
 def create(self):
  value=l.create_transition(self.sp,self.pred,self.new,l.digest(self.new),self.world,self.kernel)
  self.tp.write_text(json.dumps(value));return value
 def validate(self,value=None):
  return l.validate_transition(self.tp,l.digest(self.tp),self.snapshot,self.new,self.world,self.kernel)
 def test_transition_keeps_original_evidence_and_calls_guards(self):
  old={p:p.read_bytes() for p in (self.sp,self.pred,self.world/'result.json',self.kernel/'result.json')}
  value=self.create();self.assertEqual(self.validate(),value)
  self.assertEqual(old,{p:p.read_bytes() for p in old})
  self.assertEqual(value['source_snapshot'],self.snapshot)
  self.assertGreaterEqual(self.old.validate_build_receipt.call_count,6)
 def test_explicit_successor_pin_and_build_failure(self):
  for pin in (None,'','0'*64):
   with self.assertRaises(ValueError):l.create_transition(self.sp,self.pred,self.new,pin,self.world,self.kernel)
  self.old.validate_build_receipt.side_effect=ValueError('not terminal')
  with self.assertRaisesRegex(ValueError,'terminal'):self.create()
  self.assertFalse(self.tp.exists())
 def test_missing_pin_rejected(self):
  value=self.create();del value['inputs_sha256'][str(self.pred)]
  self.tp.write_text(json.dumps(value))
  with self.assertRaisesRegex(ValueError,'pins'):self.validate()
 def test_changed_tool_snapshot_logs_status_configs_rejected(self):
  for target in (self.pred,self.new,self.sp,self.world/'frontend.log',self.kernel/'src.conf',Path(self.proofs['world']['frontend_run'])/'status'):
   with self.subTest(path=target):
    self.create();before=target.read_bytes();target.write_bytes(before+b'changed')
    with self.assertRaises(ValueError):self.validate()
    target.write_bytes(before)
 def test_transition_digest_scope_snapshot_directory_tampering(self):
  value=self.create();pin=l.digest(self.tp);self.tp.write_text(json.dumps(value)+' ')
  with self.assertRaisesRegex(ValueError,'digest'):l.validate_transition(self.tp,pin,self.snapshot,self.new,self.world,self.kernel)
  for field,change in [('scope','BUILD_PASS'),('source_snapshot',{}),('successor','/tmp/other'),('world',str(self.kernel))]:
   v=copy.deepcopy(value);v[field]=change;self.tp.write_text(json.dumps(v))
   with self.assertRaises(ValueError):self.validate()
 def test_source_drift_and_config_mismatch(self):
  self.create();self.old.source_state.return_value={'different':1}
  with self.assertRaisesRegex(ValueError,'source drift'):self.validate()
  self.old.source_state.return_value=self.snapshot['source'];(self.kernel/'make.conf').write_text('different')
  with self.assertRaisesRegex(ValueError,'configuration'):self.create()
 def test_drift_during_receipt_validation_not_adopted(self):
  def validator(path,kind,snapshot):
   if kind=='world':(self.world/'frontend.log').write_text('changed during validation')
   return self.proofs[kind]
  self.old.validate_build_receipt.side_effect=validator
  with self.assertRaisesRegex(ValueError,'drift'):self.create()
 def test_read_once_loader_hash_checks_before_exec(self):
  self.mock.stop()
  try:
   module=l.load_pinned(self.pred,l.digest(self.pred));self.assertEqual(module.X,1)
   with self.assertRaisesRegex(ValueError,'digest'):l.load_pinned(self.pred,'0'*64)
  finally:self.mock.start()
 def test_prepare_rejects_unlinked_stage_before_checker(self):
  self.create();stage=self.root/'stage.json';stage.write_text(json.dumps({'qualification_lineage':{}}))
  with patch.object(l.subprocess,'run') as run:
   with self.assertRaisesRegex(ValueError,'bound to transition'):
    l.prepare_from_transition(self.tp,l.digest(self.tp),stage,self.root,self.root,self.root,self.root,'id',self.root,self.root,'a','b',self.root,'c',self.root)
   run.assert_not_called();self.old.prepare.assert_not_called()

 def test_successor_rejects_transition_before_make_or_stager(self):
  self.create()
  module_path=Path(__file__).with_name('qualify-pf-conditional-lab.py')
  spec=importlib.util.spec_from_file_location('successor_test',module_path)
  q=importlib.util.module_from_spec(spec);spec.loader.exec_module(q)
  with patch.object(q.subprocess,'check_output') as probe, patch.object(q.subprocess,'run') as run:
   with self.assertRaisesRegex(ValueError,'digest'):
    q.stage_record(self.snapshot,self.root,self.world,self.kernel,self.root/'newstage',self.tp,'0'*64)
   probe.assert_not_called();run.assert_not_called()

 def prepare_fixture(self):
  self.create();stage_dir=self.root/'stage';stage_dir.mkdir()
  (stage_dir/'result.json').write_text('{}')
  checker=self.root/'check-staged-elf-payload.py';checker.write_text('checker')
  inventory=self.root/'audit-staged-elf.py';inventory.write_text('inventory')
  pair=l.PAIR_CHECKER;pair_sha=l.digest(pair)
  audits=[]
  for kind in ('world','kernel'):
   audit=stage_dir/(kind+'-debug-audit.json')
   audit.write_text(json.dumps({'format':2,'kind':kind,'checker_path':str(pair),
     'checker_sha256':pair_sha,'inputs_sha256':{str(pair):pair_sha}}));audits.append(audit)
  stage=self.root/'stage-wrapper.json'
  stage.write_text(json.dumps({'qualification_lineage':{'path':str(self.tp),'sha256':l.digest(self.tp)},
   'inputs_sha256':{str(self.tp):l.digest(self.tp)},'stage_result_path':str(stage_dir/'result.json'),
   'stage_result_sha256':l.digest(stage_dir/'result.json')}))
  elfwork=self.root/'elf-result'
  args=(self.tp,l.digest(self.tp),stage,self.root,self.root,self.root,self.root,'id',self.root,
        checker,l.digest(checker),l.digest(inventory),pair,pair_sha,elfwork)
  def run(command,**kwargs):
   self.assertNotIn('--allow-legacy-pairs',command)
   self.assertEqual(command.count('--audit'),2)
   self.assertEqual(command[command.index('--stage')+1],str(stage_dir))
   elfwork.mkdir();report=elfwork/'files-sha256.json';report.write_text('{}')
   result={'result':'PASS','full_coverage_verified':True,'stage':str(stage_dir),
     'checker_sha256':l.digest(checker),'inventory_implementation_sha256':l.digest(inventory),
     'files_report_sha256':l.digest(report),'audits':{str(a):{'sha256':l.digest(a),
      'scope':'full-inventory-and-provenance'} for a in audits}}
   (elfwork/'result.json').write_text(json.dumps(result))
   return Mock(stdout='full checked',stderr='')
  self.old.prepare.return_value={'result':'PREPARED_NOT_RUN','source_snapshot':self.snapshot}
  return args,run,audits
 def test_prepare_full_gate_then_unmodified_predecessor(self):
  args,run,audits=self.prepare_fixture()
  with patch.object(l.subprocess,'run',side_effect=run):result=l.prepare_from_transition(*args)
  self.assertEqual(result['source_snapshot'],self.snapshot)
  self.old.prepare.assert_called_once()
  self.assertIn('elf_full_inventory_gate',result)
 def test_world_duplicate_or_missing_pair_provenance_stops_before_execution(self):
  args,run,audits=self.prepare_fixture();original=audits[1].read_text()
  for change in ({'kind':'world'},{'checker_sha256':'0'*64},{'inputs_sha256':{}}):
   data=json.loads(original);data.update(change);audits[1].write_text(json.dumps(data))
   with patch.object(l.subprocess,'run') as invoke:
    with self.assertRaises(ValueError):l.prepare_from_transition(*args)
    invoke.assert_not_called()
  self.old.prepare.assert_not_called()
 def test_false_full_result_rejects_before_original_prepare(self):
  args,run,audits=self.prepare_fixture()
  def bad(*a,**kw):
   value=run(*a,**kw);p=args[-1]/'result.json';data=json.loads(p.read_text())
   data['full_coverage_verified']=False;p.write_text(json.dumps(data));return value
  with patch.object(l.subprocess,'run',side_effect=bad):
   with self.assertRaisesRegex(ValueError,'full-inventory'):l.prepare_from_transition(*args)
  self.old.prepare.assert_not_called()
 def test_checker_drift_after_prepare_rejected(self):
  args,run,audits=self.prepare_fixture()
  def prepared(*a,**kw):args[9].write_text('changed checker');return {'result':'PREPARED_NOT_RUN'}
  self.old.prepare.side_effect=prepared
  with patch.object(l.subprocess,'run',side_effect=run):
   with self.assertRaisesRegex(ValueError,'drift'):l.prepare_from_transition(*args)

class VerifyTests(Tests):
 def final_fixture(self):
  args,run,audits=self.prepare_fixture()
  (self.root/'run-command.json').write_text('launch')
  self.old.prepare.return_value={'result':'PREPARED_NOT_RUN','source_snapshot':self.snapshot,
    'image_work':str(self.root),'launch_receipt_sha256':l.digest(self.root/'run-command.json')}
  with patch.object(l.subprocess,'run',side_effect=run):manifest=l.prepare_from_transition(*args)
  manifest['manifest_sha256']=l.sha(json.dumps(manifest,sort_keys=True).encode())
  path=self.root/'manifest.json';path.write_text(json.dumps(manifest))
  consumer=Mock()
  gate=json.loads((args[-1]/'result.json').read_text())
  consumer.verify.return_value=(gate['audits'],{})
  self.old.validate.return_value={'result':'PASS'}
  self.mock.stop()
  replacement=patch.object(l,'load_pinned',side_effect=lambda path,expected:consumer if Path(path)==args[9] else self.old)
  replacement.start();self.addCleanup(replacement.stop)
  return path,manifest,args,consumer
 def test_complete_verify_reruns_inventory_and_runtime(self):
  path,m,args,consumer=self.final_fixture()
  result=l.verify_from_transition(path,l.digest(path),self.root/'evidence')
  self.assertTrue(result['elf_full_inventory_reverified'])
  self.assertEqual(consumer.verify.call_count,2)
  self.old.validate.assert_called_once()
 def test_manifest_internal_external_rejected_before_runtime(self):
  path,m,args,consumer=self.final_fixture()
  with self.assertRaises(ValueError):l.verify_from_transition(path,'0'*64,self.root)
  m['hostuuid']='changed';path.write_text(json.dumps(m))
  with self.assertRaisesRegex(ValueError,'manifest changed'):l.verify_from_transition(path,l.digest(path),self.root)
  self.old.validate.assert_not_called()
 def test_stage_tool_audit_report_and_transition_drift(self):
  path,m,args,consumer=self.final_fixture()
  for target in (args[2],args[9],args[-1]/'result.json',args[-1]/'files-sha256.json',Path(m['elf_full_inventory_gate']['audits'][0]),self.tp,self.world/'frontend.log'):
   with self.subTest(target=target):
    original=target.read_bytes();target.write_bytes(original+b' ')
    with self.assertRaises(ValueError):l.verify_from_transition(path,l.digest(path),self.root)
    target.write_bytes(original)
  self.old.validate.assert_not_called()
 def test_added_payload_inventory_rejected(self):
  path,m,args,consumer=self.final_fixture()
  consumer.verify.side_effect=ValueError('full staged inventory changed')
  with self.assertRaisesRegex(ValueError,'inventory changed'):l.verify_from_transition(path,l.digest(path),self.root)
  self.old.validate.assert_not_called()
 def test_inventory_changed_during_runtime_rejected(self):
  path,m,args,consumer=self.final_fixture()
  consumer.verify.side_effect=[consumer.verify.return_value,ValueError('full staged inventory changed')]
  with self.assertRaisesRegex(ValueError,'inventory changed'):l.verify_from_transition(path,l.digest(path),self.root)
  self.old.validate.assert_called_once()
 def test_failed_runtime_stays_failed(self):
  path,m,args,consumer=self.final_fixture();self.old.validate.return_value={'result':'FAIL'}
  self.assertEqual(l.verify_from_transition(path,l.digest(path),self.root)['result'],'FAIL')
 def test_launch_drift_prevents_runtime(self):
  path,m,args,consumer=self.final_fixture();(self.root/'run-command.json').write_text('changed')
  with self.assertRaisesRegex(ValueError,'launch receipt'):l.verify_from_transition(path,l.digest(path),self.root)
  self.old.validate.assert_not_called()

class StreamingTests(unittest.TestCase):
 def test_streams_over_json_limit_without_full_read(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'frontend.log'
   with p.open('wb') as f:
    f.write(b'noise\n'*10000);f.write(b'complete action=world logs=/x stage=/y\n')
   with patch.object(l,'LIMIT',100):
    with self.assertRaises(ValueError):l.read(p)
    self.assertEqual(l.completion_lines(p,'world'),'complete action=world logs=/x stage=/y\n')
 def test_long_continuation_cannot_invent_record(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'frontend.log';p.write_bytes(b'x'*65537+b'complete action=world logs=/fake stage=/fake\n'+b'complete action=world logs=/real stage=/real\n')
   self.assertEqual(l.completion_lines(p,'world'),'complete action=world logs=/real stage=/real\n')
 def test_ambiguity_preserved(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'frontend.log';p.write_text('complete action=world logs=/a stage=/b\n'*2)
   self.assertEqual(l.completion_lines(p,'world').count('complete action='),2)

if __name__=='__main__':unittest.main()
