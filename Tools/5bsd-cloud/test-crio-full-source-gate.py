import json,tempfile,unittest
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
   with self.assertRaisesRegex(ValueError,'hash mismatch'):g.qualify(r,r,{},2,p,'0'*64)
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
    receipt=g.qualify(source,work,{},2,record_path,g.sha(record_path))[0]
   self.assertEqual(receipt['ginkgo_report_sha256'],g.sha(work/'fixture.ginkgo.json'))
   self.assertEqual(receipt['stderr_sha256'],g.sha(work/'fixture.stderr'))
   self.assertEqual(receipt['log_sha256'],g.sha(work/'fixture.go.json'))
if __name__=='__main__':unittest.main()
