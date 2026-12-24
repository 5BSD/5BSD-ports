"""Synthetic provenance/oracle fixtures; no package, Go, PF or guest execution."""
import copy,hashlib,json,tempfile,unittest,runpy,sys,subprocess
from pathlib import Path
from unittest.mock import patch
import crio_build_provenance as p

class Qualification(unittest.TestCase):
 def fixture(self,root,revision=15):
  port=root/'port';(port/'files').mkdir(parents=True);(port/'Makefile').write_text('PORTREVISION=\t'+str(revision)+'\n')
  archive=root/'crio.pkg';archive.write_bytes(b'package fixture')
  helpers={}
  for name in ('build-crio-package.py','crio_full_source_gate.py','package_runtime_dependencies.py'):
   path=root/('builder.py' if name=='build-crio-package.py' else name);path.write_text('helper fixture '+name);helpers[name]=p.sha(path)
  tier={'name':'server','package':'example/server','required_tests':['TestServer'],'ginkgo':[['policy','start']]}
  record={'port_inputs':p.port_inputs(port),'qualification_helpers':helpers,'tiers':[tier]}
  rp=root/'record.json';rp.write_text(json.dumps(record))
  go=root/'server.go.json';go.write_text(''.join(json.dumps(e)+'\n' for e in [{'Package':'example/server','Action':'run','Test':'TestServer'},{'Package':'example/server','Action':'pass','Test':'TestServer'},{'Package':'example/server','Action':'pass'}]))
  err=root/'server.stderr';err.write_text('stderr fixture')
  g=root/'server.ginkgo.json';g.write_text(json.dumps([{'SuiteSucceeded':True,'SpecReports':[{'ContainerHierarchyTexts':['policy'],'LeafNodeText':'start','State':'passed'}]}]))
  result={'result':'PASS','required_tests':tier['required_tests'],'required_specs':tier['ginkgo'],'log_sha256':p.sha(go),'stderr_sha256':p.sha(err),'ginkgo_report_sha256':p.sha(g)}
  report={n:'PASS' for n in ('result','checksum','patch','stage','check-plist','package')}
  report.update(port_inputs=record['port_inputs'],package_path=str(archive),package_sha256=p.sha(archive),stage_binary_sha256=hashlib.sha256(b'staged crio fixture').hexdigest(),candidate_record_sha256=p.sha(rp),builder_sha256=helpers['build-crio-package.py'],full_source_tiers=[result])
  report_path=root/'result.json';report_path.write_text(json.dumps(report))
  item={'build_report':str(report_path),'archive':str(archive),'sha256':p.sha(archive),'candidate_record':str(rp),'candidate_record_sha256':p.sha(rp)}
  return port,item,report,report_path
 def verify(self,item,port):
  return p.verify_crio_build(item,port)
 def test_complete_evidence_and_legacy14(self):
  with tempfile.TemporaryDirectory(dir='/usr/obj') as d:
   port,item,report,path=self.fixture(Path(d));got=self.verify(item,port);self.assertEqual(len(got['full_source_tiers']),1)
  with tempfile.TemporaryDirectory(dir='/usr/obj') as d:
   port,item,report,path=self.fixture(Path(d),14)
   item.pop('candidate_record');item.pop('candidate_record_sha256');report.pop('full_source_tiers');report.pop('candidate_record_sha256');path.write_text(json.dumps(report))
   self.assertNotIn('full_source_tiers',self.verify(item,port))
 def test_missing_record_or_tier_or_builder_identity_rejected(self):
  for kind in ('record','pin','tiers','empty','builder','record-binding'):
   with self.subTest(kind=kind),tempfile.TemporaryDirectory(dir='/usr/obj') as d:
    port,item,report,path=self.fixture(Path(d))
    if kind=='record':item.pop('candidate_record')
    elif kind=='pin':item['candidate_record_sha256']='0'*64
    elif kind=='tiers':report.pop('full_source_tiers')
    elif kind=='empty':report['full_source_tiers']=[]
    elif kind=='builder':report['builder_sha256']='0'*64
    else:report['candidate_record_sha256']='0'*64
    path.write_text(json.dumps(report))
    with self.assertRaises(ValueError):self.verify(item,port)
 def test_all_raw_log_mismatches_rejected(self):
  for name in ('server.go.json','server.stderr','server.ginkgo.json'):
   with self.subTest(name=name),tempfile.TemporaryDirectory(dir='/usr/obj') as d:
    root=Path(d);port,item,report,path=self.fixture(root);(root/name).write_text('changed')
    with self.assertRaisesRegex(ValueError,'raw qualification log'):self.verify(item,port)
 def test_rehashed_missing_go_pass_or_skipped_ginkgo_still_rejected(self):
  for kind in ('go','ginkgo'):
   with self.subTest(kind=kind),tempfile.TemporaryDirectory(dir='/usr/obj') as d:
    root=Path(d);port,item,report,path=self.fixture(root)
    if kind=='go':
     raw=root/'server.go.json';raw.write_text(json.dumps({'Action':'pass','Package':'example/server'})+'\n');report['full_source_tiers'][0]['log_sha256']=p.sha(raw)
    else:
     raw=root/'server.ginkgo.json';data=json.loads(raw.read_text());data[0]['SpecReports'][0]['State']='skipped';raw.write_text(json.dumps(data));report['full_source_tiers'][0]['ginkgo_report_sha256']=p.sha(raw)
    path.write_text(json.dumps(report))
    with self.assertRaises(ValueError):self.verify(item,port)
 def test_handler_patch_cannot_use_legacy14_escape(self):
  with tempfile.TemporaryDirectory(dir='/usr/obj') as d:
   port,item,report,path=self.fixture(Path(d),14);(port/'files/policy').write_text('+RequiredImageOS')
   report['port_inputs']=p.port_inputs(port);report.pop('full_source_tiers');path.write_text(json.dumps(report));item.pop('candidate_record')
   with self.assertRaisesRegex(ValueError,'externally pinned'):self.verify(item,port)
 def test_deployer_passes_external_pin_before_any_remote_operation(self):
  with tempfile.TemporaryDirectory(dir='/usr/obj') as d:
   root=Path(d);port,item,report,path=self.fixture(root)
   script=Path(__file__).with_name('deploy-crio-package-lab.py')
   argv=[str(script),'--build-report',str(path),'--ports',str(root),'--key',str(root/'key'),'--known-hosts',str(root/'hosts'),'--work',str(root/'new'),'--ssh-port','22250','--candidate-record',item['candidate_record'],'--candidate-record-sha256',item['candidate_record_sha256']]
   class BeforeRemote(Exception):pass
   with patch.object(sys,'argv',argv),patch.object(Path,'is_relative_to',return_value=True),patch.object(p,'verify_crio_build',side_effect=BeforeRemote) as verify,patch.object(subprocess,'run') as run,patch.object(subprocess,'check_output') as output:
    with self.assertRaises(BeforeRemote):runpy.run_path(str(script),run_name='__main__')
    selected=verify.call_args.args[0]
    self.assertEqual(selected['candidate_record'],item['candidate_record'])
    self.assertEqual(selected['candidate_record_sha256'],item['candidate_record_sha256'])
    run.assert_not_called();output.assert_not_called()
if __name__=='__main__':unittest.main()
