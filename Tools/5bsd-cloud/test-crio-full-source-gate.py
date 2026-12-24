import importlib.util,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import crio_full_source_gate as g
class Gates(unittest.TestCase):
 def test_go_requires_real_named_pass(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'go.json';pkg='p'
   valid=[dict(Action='run',Package=pkg,Test='TestX'),dict(Action='pass',Package=pkg,Test='TestX'),dict(Action='pass',Package=pkg)]
   for rows,good in [(valid,True),(valid[1:],False),(valid[:1]+valid[2:],False),([dict(Action='skip',Package=pkg,Test='TestX')]+valid,False),([],False)]:
    p.write_text(''.join(json.dumps(x)+'\n' for x in rows))
    if good:g.verify_go(p,pkg,['TestX'])
    else:
     with self.assertRaises(ValueError):g.verify_go(p,pkg,['TestX'])
 def test_ginkgo_requires_actual_spec_not_suite_exit(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'g.json'
   for state,good in [('passed',True),('skipped',False),('pending',False),('failed',False)]:
    p.write_text(json.dumps([dict(SuiteSucceeded=True,SpecReports=[dict(ContainerHierarchyTexts=['policy'],LeafNodeText='start',State=state)])]))
    if good:g.verify_ginkgo(p,[['policy','start']])
    else:
     with self.assertRaises(ValueError):g.verify_ginkgo(p,[['policy','start']])
   p.write_text(json.dumps([dict(SuiteSucceeded=True,SpecReports=[])]))
   with self.assertRaises(ValueError):g.verify_ginkgo(p,[['policy','start']])
 def test_ginkgo_suite_node_with_null_hierarchy(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'g.json'
   suite=dict(ContainerHierarchyTexts=None,LeafNodeText='setup',State='passed')
   spec=dict(ContainerHierarchyTexts=['policy'],LeafNodeText='start',State='passed')
   def write(specs):p.write_text(json.dumps([dict(SuiteSucceeded=True,SpecReports=specs)]))
   write([suite,spec]);g.verify_ginkgo(p,[['policy','start']])
   for rows in ([suite],[suite,spec,spec],[suite,dict(spec,State='skipped')]):
    write(rows)
    with self.assertRaises(ValueError):g.verify_ginkgo(p,[['policy','start']])
 def test_full_source_and_workspace_drift(self):
  with tempfile.TemporaryDirectory() as d:
   r=Path(d);(r/'vendor').mkdir()
   for name in ['go.mod','go.sum','vendor/modules.txt','actual.go','go.work']:(r/name).write_text(name)
   record=dict(source_files=g.tree(r),workspace_presence={'go.work':True,'go.work.sum':False})
   g.verify_source(r,record)
   for name in ('actual.go','go.work','vendor/modules.txt'):
    p=r/name;old=p.read_text();p.write_text('mutated')
    with self.assertRaises(ValueError):g.verify_source(r,record)
    p.write_text(old)
   (r/'stub.go').write_text('package fake')
   with self.assertRaises(ValueError):g.verify_source(r,record)
 def test_record_hash_checked_before_any_command(self):
  with tempfile.TemporaryDirectory() as d:
   r=Path(d);p=r/'record';p.write_text('{}')
   with self.assertRaisesRegex(ValueError,'hash mismatch'):g.qualify(r,r,{},2,p,'0'*64,15)
 def test_revision_and_status_bound(self):
  for revision in (15,18):
   record={'revision':revision,'status':'SOURCE_ONLY_NOT_COMPILED_NOT_RUN'}
   g.verify_revision(record,revision)
   for bad in (revision+1,True,-1,'18'):
    with self.assertRaises(ValueError):g.verify_revision(record,bad)
   for bad in (True,'18',None):
    with self.assertRaises(ValueError):g.verify_revision(dict(record,revision=bad),revision)
   with self.assertRaises(ValueError):g.verify_revision(dict(record,status='PASS'),revision)
 def test_tiers_require_named_executed_tests(self):
  valid={'name':'tier','package':'p','target':'./p','run':'^TestX$','required_tests':['TestX']}
  g.verify_tiers([valid]);g.verify_tiers([dict(valid,ginkgo=[['suite','spec']],focus='suite')])
  bad=[None,[],{},[None],[dict(valid,required_tests=[])],[dict(valid,required_tests=[''])],[dict(valid,required_tests=['TestX','TestX'])],[dict(valid,name='../escape')],[valid,valid],[dict(valid,run='')],[dict(valid,ginkgo=[],focus='suite')],[dict(valid,ginkgo=[['suite']],focus='suite')],[dict(valid,ginkgo=[['suite','spec'],['suite','spec']],focus='suite')],[dict(valid,ginkgo=[['suite','spec']],focus='')]]
  for tiers in bad:
   with self.subTest(tiers=tiers):
    with self.assertRaises(ValueError):g.verify_tiers(tiers)
 def test_qualify_checks_source_and_empty_tiers_before_commands(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);source=root/'src';source.mkdir();work=root/'work';work.mkdir();(source/'vendor').mkdir()
   for name in ('go.mod','go.sum','vendor/modules.txt'):(source/name).write_text(name)
   record={'revision':18,'status':'SOURCE_ONLY_NOT_COMPILED_NOT_RUN','source_files':g.tree(source),'workspace_presence':{'go.work':False,'go.work.sum':False},'tiers':[]}
   path=root/'record.json';path.write_text(json.dumps(record))
   with patch.object(g.subprocess,'run') as cmd:
    with self.assertRaisesRegex(ValueError,'nonempty qualification tiers'):g.qualify(source,work,{},2,path,g.sha(path),18)
    cmd.assert_not_called()
   (source/'go.mod').write_text('changed')
   with patch.object(g.subprocess,'run') as cmd:
    with self.assertRaisesRegex(ValueError,'full source input mismatch'):g.qualify(source,work,{},2,path,g.sha(path),18)
    cmd.assert_not_called()
 def test_extra_tags_are_explicit_and_cannot_replace_base_tags(self):
  valid={'name':'tier','package':'p','target':'./p','run':'^TestX$','required_tests':['TestX']}
  g.verify_tiers([dict(valid,extra_tags=['criostats_test'])])
  for tags in ([],['test'],['criostats_test','test'],['criostats_test','criostats_test'],'criostats_test',None):
   with self.subTest(tags=tags):
    with self.assertRaises(ValueError):g.verify_tiers([dict(valid,extra_tags=tags)])
  with tempfile.TemporaryDirectory() as d:
   root=Path(d); source=root/'source';source.mkdir();work=root/'work';work.mkdir();(source/'vendor').mkdir()
   for n in ('go.mod','go.sum','vendor/modules.txt'):(source/n).write_text(n)
   tiers=[dict(valid,name='ordinary'),dict(valid,name='stats',extra_tags=['criostats_test'])]
   record={'revision':15,'status':'SOURCE_ONLY_NOT_COMPILED_NOT_RUN','source_files':g.tree(source),'workspace_presence':{'go.work':False,'go.work.sum':False},'tiers':tiers}
   record_path=root/'record.json';record_path.write_text(json.dumps(record))
   commands=[]
   def simulated_go(command,**kwargs):
    commands.append(command)
    rows=[dict(Action='run',Package='p',Test='TestX'),dict(Action='pass',Package='p',Test='TestX'),dict(Action='pass',Package='p')]
    kwargs['stdout'].write((''.join(json.dumps(x)+'\n' for x in rows)).encode());kwargs['stdout'].flush()
   with patch.object(g.subprocess,'run',side_effect=simulated_go):g.qualify(source,work,{},2,record_path,g.sha(record_path),15)
   self.assertIn('-tags=test,containers_image_openpgp,containers_image_ostree_stub',commands[0])
   self.assertIn('-tags=test,containers_image_openpgp,containers_image_ostree_stub,criostats_test',commands[1])

 def test_revision_read_from_make(self):
  spec=importlib.util.spec_from_file_location('crio_builder',Path(__file__).with_name('build-crio-package.py'))
  b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
  for output,wanted in [('18\n',18),('0\n',0)]:
   with patch.object(b.subprocess,'check_output',return_value=output) as call:
    self.assertEqual(b.port_revision(Path('/ports/sysutils/cri-o'),Path('/ports'),{'PATH':'/bin'}),wanted)
    self.assertEqual(call.call_args.args[0],['make','-C','/ports/sysutils/cri-o','PORTSDIR=/ports','__MAKE_CONF=/dev/null','-V','PORTREVISION'])
    self.assertEqual(call.call_args.kwargs['env'],{'PATH':'/bin'})
  for output in ('','-1','01','18\n19','${REV}'):
   with patch.object(b.subprocess,'check_output',return_value=output):
    with self.assertRaises(ValueError):b.port_revision(Path('/p'),Path('/p'),{})
  with patch.dict('os.environ',{'PORTREVISION':'99','PKG_DBDIR':'/bad','GOPROXY':'https://bad','MAKEFLAGS':'bad'}):
   env=b.build_env(Path('/usr/obj/work'))
   self.assertNotIn('PORTREVISION',env);self.assertNotIn('MAKEFLAGS',env)
   self.assertEqual(env['PKG_DBDIR'],'/usr/obj/work/package-db')
   self.assertEqual(env['GOPROXY'],'off');self.assertEqual(env['GOSUMDB'],'off')
  base=b.make_base(Path('/p/sysutils/cri-o'),Path('/p'),Path('/w'),Path('/d'),16)
  for arg in ('PORTSDIR=/p','__MAKE_CONF=/dev/null','DISTDIR=/d','PKG_DBDIR=/w/package-db','FETCH_CMD=/usr/bin/false','GO_GOSUMDB=off','MAKE_JOBS_NUMBER=16'):
   self.assertIn(arg,base)
 def test_raw_reports_and_stderr_are_bound_in_receipt(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);source=root/'source';source.mkdir();work=root/'work';work.mkdir();(source/'vendor').mkdir()
   for n in ('go.mod','go.sum','vendor/modules.txt'):(source/n).write_text(n)
   record={'revision':15,'status':'SOURCE_ONLY_NOT_COMPILED_NOT_RUN','source_files':g.tree(source),'workspace_presence':{'go.work':False,'go.work.sum':False},'tiers':[{'name':'fixture','package':'p','target':'./p','run':'^TestX$','required_tests':['TestX'],'ginkgo':[['policy','start']],'focus':'policy'}]}
   record_path=root/'record.json';record_path.write_text(json.dumps(record))
   def simulated_go(command,**kwargs):
    # Synthetic oracle fixture, never a Go/runtime qualification result.
    rows=[dict(Action='run',Package='p',Test='TestX'),dict(Action='pass',Package='p',Test='TestX'),dict(Action='pass',Package='p')]
    kwargs['stdout'].write((''.join(json.dumps(x)+'\n' for x in rows)).encode());kwargs['stdout'].flush()
    kwargs['stderr'].write(b'compiler diagnostic fixture\n');kwargs['stderr'].flush()
    (work/'fixture.ginkgo.json').write_text(json.dumps([dict(SuiteSucceeded=True,SpecReports=[dict(ContainerHierarchyTexts=['policy'],LeafNodeText='start',State='passed')])]))
   with patch.object(g.subprocess,'run',side_effect=simulated_go):
    receipt=g.qualify(source,work,{},2,record_path,g.sha(record_path),15)[0]
   self.assertEqual(receipt['ginkgo_report_sha256'],g.sha(work/'fixture.ginkgo.json'))
   self.assertEqual(receipt['stderr_sha256'],g.sha(work/'fixture.stderr'))
   self.assertEqual(receipt['log_sha256'],g.sha(work/'fixture.go.json'))
if __name__=='__main__':unittest.main()
