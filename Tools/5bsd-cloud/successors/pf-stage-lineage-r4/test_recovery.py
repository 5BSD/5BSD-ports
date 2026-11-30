import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import qualification_lineage as l
import recovered_build as r

class Recovery(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);self.root=Path(self.t.name)
  self.original=self.root/'world';self.original.mkdir();self.front=self.root/'objects/build-bsd';self.front.parent.mkdir()
  self.front.write_text('new');self.oldsha=l.sha(b'old');self.newsha=l.digest(self.front)
  p=patch.object(r,'FRONTEND',self.front);p.start();self.addCleanup(p.stop)
  self.pred=self.root/'old.py';self.pred.write_text('old source');self.val=self.root/'validator.py';self.val.write_text('validator')
  self.snapshot={'result':'SOURCE_SNAPSHOT','tool_sha256':l.digest(self.pred),'source':{'head':'head','diff_sha256':l.sha(b'diff')}}
  self.sp=self.root/'snapshot.json';self.sp.write_text(json.dumps(self.snapshot))
  self.validator=Mock(unsafe=True);self.validator.source_state.return_value={}
  p=patch.object(l,'load_pinned',return_value=self.validator);p.start();self.addCleanup(p.stop)
  for name,content in {'source-head':'head\n','source.diff':'diff','exit-status':'0\n','frontend.log':'complete action=world logs=/x stage=\n','src.conf':'WITH_TESTS=yes\n','make.conf':'','src-env.conf':'','local_delivery_test.sh':Path('/usr/src/tests/sys/netpfil/pf/openbsd/local_delivery_test.sh').read_text()}.items():(self.original/name).write_text(content)
  (self.original/'result.json').write_text(json.dumps({'result':'FAIL','mode':'build-record','error':'ValueError: missing or ambiguous frontend completion record'}))
  self.receipt=self.root/'frontend.json';source=Path('/usr/src/usr.sbin/bsd-build')
  for n in ('obj.log','all.log'):(self.root/n).write_text(n)
  self.receipt.write_text(json.dumps({'result':'BUILT_NOT_INSTALLED','exit_code':0,'logical_cpus':os.cpu_count(),'binary_path':str(self.front),'binary_sha256':self.oldsha,'source_inputs':{str(p):l.digest(p) for p in source.rglob('*') if p.is_file() and not p.is_symlink()},'commands':[['nice','-n','20','make','-C',str(source),'-j',str(os.cpu_count()),t] for t in ('obj','all')],'logs':{n:l.digest(self.root/n) for n in ('obj.log','all.log')}}))
  command=[str(self.front),'world','--jobs','auto','--kernel','GENERIC','--build-profile','development','--signing','unsigned','--src-conf',str(self.original/'src.conf'),'--make-conf',str(self.original/'make.conf'),'--src-env-conf',str(self.original/'src-env.conf')]
  inputs={str(self.front):self.oldsha,**{str(p):l.digest(p) for p in [self.pred,self.receipt,*[self.original/n for n in ('src.conf','make.conf','src-env.conf')]]}}
  self.attempt={'result':'NOT_COMPLETED','jobs':os.cpu_count(),'command':command,'plan_command':[command[0],'plan',*command[1:],'--format','json'],'inputs_sha256':inputs}
  (self.original/'build-attempt.json').write_text(json.dumps(self.attempt))
  plan=[{'record':'request','action':'world','jobs':os.cpu_count(),'kernel':'GENERIC','target':'amd64','target_arch':'amd64','build_profile':'development','signing':'unsigned'},
        {'record':'step','name':'buildworld','argv':['env','MAKEOBJDIRPREFIX=/usr/obj','make','-C','/usr/src','-j',str(os.cpu_count()),'TARGET=amd64','TARGET_ARCH=amd64',*[v+'='+str(self.original/n) for v,n in [('SRCCONF','src.conf'),('__MAKE_CONF','make.conf'),('SRC_ENV_CONF','src-env.conf')]],'buildworld']}]
  (self.original/'frontend-plan.jsonl').write_text(''.join(json.dumps(record)+'\n' for record in plan))
  self.run=self.root/'run';self.run.mkdir();(self.run/'status').write_text('complete')
  lines=['cc -c /usr/src/usr.sbin/bsd-build/build-bsd.c -o build-bsd.pieo\n','cc -o build-bsd.full build-bsd.pieo -lmd\n','objcopy --only-keep-debug build-bsd.full build-bsd.debug\n','objcopy --strip-debug --add-gnu-debuglink=build-bsd.debug  build-bsd.full build-bsd\n']
  self.step=self.run/'world.log';self.step.write_text(''.join(lines));self.validator.frontend_completion.return_value=(self.run,self.step)
  for suffix in ('.full','.debug','.pieo'):Path(str(self.front)+suffix).write_text(suffix)
  self.policy={'format':1,'scope':'TRUSTED_LOCAL_FRONTEND_SELF_REBUILD','frontend':str(self.front),'frontend_receipt':str(self.receipt),'predecessor':str(self.pred),'before_sha256':self.oldsha,'after_sha256':self.newsha,'step_sha256':l.digest(self.step),'output_lines':{role:{'line':i+1,'sha256':l.sha(line.encode())} for i,(role,line) in enumerate(zip(('compile','link','debug','strip'),lines))},'outputs_sha256':{str(self.front)+s:l.digest(Path(str(self.front)+s)) for s in ('','.full','.debug','.pieo')}}
  self.policy.update(snapshot_path=str(self.sp),snapshot_sha256=l.digest(self.sp),original_build=str(self.original),attempt_sha256=l.digest(self.original/'build-attempt.json'))
  self.pp=self.root/'policy.json';self.writepolicy()
 def writepolicy(self):self.pp.write_text(json.dumps(self.policy))
 def evaluate(self):return r.evaluate(self.original,self.sp,self.val,l.digest(self.val),self.pp,l.digest(self.pp))
 def test_explicit_completion_and_original_unchanged(self):
  before={p:p.read_bytes() for p in self.original.iterdir()};proof=self.evaluate()
  self.assertEqual(proof['result'],r.KIND);self.assertNotEqual(proof['self_rebuild']['before_sha256'],proof['self_rebuild']['after_sha256'])
  self.assertEqual(before,{p:p.read_bytes() for p in self.original.iterdir()})
 def test_previous_reviewed_recovery_helper_pins_revalidated(self):
  out=self.root/'recovered';proof=r.materialize(out,original=self.original,snapshot_path=self.sp,validator_path=self.val,validator_sha=l.digest(self.val),policy_path=self.pp,policy_sha=l.digest(self.pp))
  names={str(Path(r.__file__).resolve()),str(Path(l.__file__).resolve())}
  for name in names:proof['inputs_sha256'].pop(name)
  prior={}
  for name in ('recovered_build.py','qualification_lineage.py'):
   old=self.root/'prior'/name;old.parent.mkdir(parents=True,exist_ok=True)
   source=Path(r.__file__) if name=='recovered_build.py' else Path(l.__file__)
   old.write_bytes(source.read_bytes());prior[str(old)]=l.digest(old);proof['inputs_sha256'][str(old)]=prior[str(old)]
  (out/'result.json').write_text(json.dumps(proof))
  with patch.dict(r.LEGACY_HELPERS,prior,clear=True):
   self.assertEqual(r.validate(out,'world',self.snapshot),proof)
   changed=Path(next(iter(prior)));changed.write_text('changed helper')
   with self.assertRaisesRegex(ValueError,'input drift'):r.validate(out,'world',self.snapshot)

 def test_snapshot_metadata_change_rejected(self):
  data=json.loads(self.sp.read_text());data['qualification_features']=['changed'];self.sp.write_text(json.dumps(data))
  with self.assertRaisesRegex(ValueError,'snapshot/build/attempt'):self.evaluate()
 def test_other_input_drift_and_unknown_exception(self):
  (self.original/'src.conf').write_text('drift')
  with self.assertRaises(ValueError):self.evaluate()
 def test_unreviewed_replacement(self):
  self.front.write_text('another')
  with self.assertRaises(ValueError):self.evaluate()
 def test_failure_exit_and_output_roles(self):
  for change in ('exit','failure','roles'):
   with self.subTest(change=change):
    files={p:p.read_bytes() for p in (self.original/'exit-status',self.original/'result.json',self.pp)}
    if change=='exit':(self.original/'exit-status').write_text('1')
    elif change=='failure':(self.original/'result.json').write_text('{}')
    else:self.policy['output_lines'].pop('debug');self.writepolicy()
    with self.assertRaises(ValueError):self.evaluate()
    for p,b in files.items():p.write_bytes(b)
 def test_wrong_command_role_even_pinned(self):
  text=self.step.read_text().replace(' -lmd',' -lwrong').replace(' -o build-bsd.full',' -o attacker.full')
  self.step.write_text(text);self.policy['step_sha256']=l.digest(self.step);self.policy['output_lines']['link']['sha256']=l.sha(text.splitlines(keepends=True)[1].encode());self.writepolicy()
  with self.assertRaisesRegex(ValueError,'semantics'):self.evaluate()
 def test_materialized_proof_and_copies_revalidated(self):
  out=self.root/'recovered'
  proof=r.materialize(out,original=self.original,snapshot_path=self.sp,validator_path=self.val,validator_sha=l.digest(self.val),policy_path=self.pp,policy_sha=l.digest(self.pp))
  self.assertEqual(r.validate(out,'world',self.snapshot),proof)
  (out/'source-head').write_text('changed')
  with self.assertRaises(ValueError):r.validate(out,'world',self.snapshot)
 def test_missing_output_and_mutated_frontend_source_receipt(self):
  Path(str(self.front)+'.debug').unlink()
  with self.assertRaises((ValueError,FileNotFoundError)):self.evaluate()
 def test_no_kernel_recovery(self):
  out=self.root/'recovered';out.mkdir();(out/'result.json').write_text(json.dumps(self.evaluate()))
  with self.assertRaises(ValueError):r.validate(out,'kernel',self.snapshot)

class FrontendCopy(unittest.TestCase):
 def test_explicit_copy_origin_and_drift(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);obj=root/'obj';obj.write_text('binary');copy=root/'copy';copy.write_text('binary');copy.chmod(0o500)
   proof={'source_snapshot':{'source':'fixed'},'self_rebuild':{'after_sha256':l.digest(obj)}}
   recovery=root/'result.json';recovery.write_text(json.dumps(proof))
   with patch.object(r,'FRONTEND',obj),patch.object(r,'validate',return_value=proof),patch.object(Path,'is_relative_to',return_value=True):
    result=r.frontend_receipt(recovery,l.digest(recovery),copy)
    self.assertEqual(result['result'],r.FRONTEND_KIND)
    receipt=root/'copy.json';receipt.write_text(json.dumps(result));self.assertEqual(r.check_frontend(receipt,copy,proof['source_snapshot']),result)
    copy.unlink();os.link(obj,copy);obj.chmod(0o500)
    with self.assertRaisesRegex(ValueError,'single-link'):r.frontend_receipt(recovery,l.digest(recovery),copy)
    copy.unlink();copy.write_text('binary');copy.chmod(0o700)
    with self.assertRaisesRegex(ValueError,'nonwritable'):r.frontend_receipt(recovery,l.digest(recovery),copy)
    copy.write_text('changed');copy.chmod(0o500)
    with self.assertRaisesRegex(ValueError,'identity'):r.frontend_receipt(recovery,l.digest(recovery),copy)
 def test_recovery_failure_not_bypassed(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'result';p.write_text(json.dumps({'source_snapshot':{}}))
   with patch.object(r,'validate',side_effect=ValueError('recovery invalid')):
    with self.assertRaisesRegex(ValueError,'recovery invalid'):r.frontend_receipt(p,l.digest(p),Path(d)/'copy')

if __name__=='__main__':unittest.main()
