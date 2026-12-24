import hashlib, json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
# Test this tree's module (and the worker_package_build_provenance it
# imports), whatever the current directory.
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import ocijail_deploy_provenance as m
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
class Verify(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name)/'result.json';self.runtime=b'ocijail';self.report={k:'PASS' for k in m.REQUIRED};self.report.update(result='PASS',package_payload_matches_stage=True,package_path='/usr/obj/ocijail.pkg',package_sha256='1'*64,stage_binary_sha256=hashlib.sha256(self.runtime).hexdigest());self.manifest={'name':'ocijail','origin':'sysutils/ocijail','version':'1_15','abi':'FreeBSD:16:amd64'};self.crio={'deps':{'ocijail':{'version':'1_15'}},'abi':'FreeBSD:16:amd64'}
 def tearDown(self):self.tmp.cleanup()
 def output(self,cmd):
  if cmd[-1]=='/usr/local/bin/ocijail':return self.runtime
  return json.dumps(self.crio if cmd[-2]=='crio.pkg' else self.manifest).encode()
 def call(self):
  self.p.write_text(json.dumps(self.report))
  with patch.object(Path,'is_relative_to',return_value=True), patch.object(m,'verify_port_package_build',return_value={'verified':True}), patch.object(m,'verify_gate_evidence'), patch.object(m,'verify_source_evidence'), patch.object(m.subprocess,'check_output',side_effect=self.output):
   return m.verify_runtime(self.p,Path('/fake/port'),'crio.pkg')
 def test_pass(self):self.assertEqual(self.call()['version'],'1_15')
 def test_missing_test(self):
  self.report['test-ocijail-user']='FAIL'
  with self.assertRaises(ValueError):self.call()
 def test_rss_path_check_required(self):
  del self.report['rss-path-removed']
  with self.assertRaises(ValueError):self.call()
 def test_payload(self):
  self.report['stage_binary_sha256']='0'*64
  with self.assertRaises(ValueError):self.call()
 def test_unverified_payload(self):
  self.report['package_payload_matches_stage']=False
  with self.assertRaises(ValueError):self.call()
 def test_legacy_rejected(self):
  del self.report['package_path']
  with self.assertRaises(ValueError):self.call()
 def test_wrong_origin(self):
  self.manifest['origin']='sysutils/other'
  with self.assertRaises(ValueError):self.call()
 def test_wrong_version(self):
  self.crio['deps']['ocijail']['version']='1_14'
  with self.assertRaises(ValueError):self.call()
 def test_wrong_abi(self):
  self.crio['abi']='FreeBSD:15:amd64'
  with self.assertRaises(ValueError):self.call()
 def test_missing_abi(self):
  del self.crio['abi']; del self.manifest['abi']
  with self.assertRaises(ValueError):self.call()
 def test_port_verifier_failure(self):
  self.p.write_text(json.dumps(self.report))
  with patch.object(Path,'is_relative_to',return_value=True),patch.object(m,'verify_port_package_build',side_effect=ValueError('port drift')),patch.object(m,'verify_gate_evidence'),patch.object(m,'verify_source_evidence'):
   with self.assertRaisesRegex(ValueError,'port drift'):m.verify_runtime(self.p,Path('/fake/port'),'crio.pkg')
class Digests(unittest.TestCase):
 def test_lowercase_digest(self): self.assertEqual(m.require_digest('a'*64,'digest'),'a'*64)
 def test_shell_payloads_and_bad_digests(self):
  for value in (None, '', 'A'*64, 'a'*63, 'a'*65, 'a'*64+'; touch /tmp/pwn', '$(id)', 'a'*63+'\n'):
   with self.subTest(value=value), self.assertRaises(ValueError):m.require_digest(value,'digest')
 def test_runtime_malicious_digest(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'result.json';r={k:'PASS' for k in m.REQUIRED};r.update(result='PASS',package_payload_matches_stage=True,package_path='/usr/obj/ocijail.pkg',package_sha256='a'*64,stage_binary_sha256='$(touch /tmp/pwn)');p.write_text(json.dumps(r))
   with patch.object(Path,'is_relative_to',return_value=True),patch.object(m,'verify_gate_evidence'),patch.object(m,'verify_source_evidence'),patch.object(m,'verify_port_package_build') as verify:
    with self.assertRaises(ValueError):m.verify_runtime(p,Path('/fake/port'),'crio.pkg')
    verify.assert_not_called()
class Evidence(unittest.TestCase):
 # The maintained builder and gate inputs of this tree, with a synthetic
 # report and logs; no retained receipt is needed.
 def setUp(self):
  import shutil
  self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);self.tools=root/'tools';self.tools.mkdir();self.result=root/'result';self.result.mkdir()
  for name in (*m.GATE_FILES,'build-ocijail-package.py'):shutil.copyfile(HERE/name,self.tools/name)
  (self.result/'user-gates').mkdir()
  for name in m.GATE_FILES:shutil.copyfile(HERE/name,self.result/'user-gates'/name)
  for name,marker in m.GATE_MARKERS.items():(self.result/name).write_text('build output\n'+marker+'\n')
  (self.result/'upstream-create-test.log').write_text('............\nRan 12 tests in 1.000s\n\nOK\n')
  self.report={'builder_sha256':digest(HERE/'build-ocijail-package.py'),'user_gate_inputs':{n:digest(HERE/n) for n in m.GATE_FILES}}
 def tearDown(self):self.tmp.cleanup()
 def test_pass(self):m.verify_gate_evidence(self.report,self.result,self.tools)
 def test_builder_changed(self):
  (self.tools/'build-ocijail-package.py').write_text('changed')
  with self.assertRaises(ValueError):m.verify_gate_evidence(self.report,self.result,self.tools)
 def test_fixture_changed(self):
  (self.result/'user-gates'/m.GATE_FILES[0]).write_text('changed')
  with self.assertRaises(ValueError):m.verify_gate_evidence(self.report,self.result,self.tools)
 def test_log_missing_marker(self):
  (self.result/'test-ocijail-user.log').write_text('failure')
  with self.assertRaises(ValueError):m.verify_gate_evidence(self.report,self.result,self.tools)
 def test_zero_create_tests(self):
  (self.result/'upstream-create-test.log').write_text('Ran 0 tests in 0.001s\n\nOK\n')
  with self.assertRaises(ValueError):m.verify_gate_evidence(self.report,self.result,self.tools)
 def test_rss_log_missing_marker(self):
  (self.result/'rss-path-removed.log').write_text('rss-path-removed: RCTL memory path in create.cpp\n')
  with self.assertRaises(ValueError):m.verify_gate_evidence(self.report,self.result,self.tools)
 def test_skipped_create_tests(self):
  (self.result/'upstream-create-test.log').write_text('Ran 12 tests in 1.000s\n\nOK (skipped=12)\n')
  with self.assertRaises(ValueError):m.verify_gate_evidence(self.report,self.result,self.tools)
 def test_create_log_incomplete(self):
  (self.result/'upstream-create-test.log').write_text('Ran 12 tests in 1s')
  with self.assertRaises(ValueError):m.verify_gate_evidence(self.report,self.result,self.tools)
class SourceEvidence(unittest.TestCase):
 # A synthetic retained work tree laid out as the ports framework leaves it.
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);self.reportdir=root/'report';self.reportdir.mkdir()
  self.port=root/'ports/sysutils/ocijail';self.port.mkdir(parents=True)
  self.work=self.reportdir/'workdirs'/str(self.port.resolve()).lstrip('/')/'work'
  self.source=self.work/'ocijail-0.6.1';(self.source/'ocijail').mkdir(parents=True)
  (self.source/'ocijail/process.cpp').write_text('int process;\n')
  (self.source/'ocijail/create.h').write_text('#pragma once\n')
  (self.work/'headers/include/nlohmann').mkdir(parents=True);(self.work/'headers/include/nlohmann/json.hpp').write_text('// json\n')
  (self.work/'headers/CLI11-2.3.2/include/CLI').mkdir(parents=True);(self.work/'headers/CLI11-2.3.2/include/CLI/CLI.hpp').write_text('// cli\n')
  self.report={'user_gate_process_sha256':digest(self.source/'ocijail/process.cpp'),
   'header_inputs':{'source/ocijail/create.h':digest(self.source/'ocijail/create.h'),
    'json/nlohmann/json.hpp':digest(self.work/'headers/include/nlohmann/json.hpp'),
    'cli/CLI/CLI.hpp':digest(self.work/'headers/CLI11-2.3.2/include/CLI/CLI.hpp')}}
 def tearDown(self):self.tmp.cleanup()
 def test_pass(self):m.verify_source_evidence(self.report,self.reportdir,self.port)
 def test_process_changed(self):
  (self.source/'ocijail/process.cpp').write_text('changed')
  with self.assertRaises(ValueError):m.verify_source_evidence(self.report,self.reportdir,self.port)
 def test_header_changed(self):
  (self.source/'ocijail/create.h').write_text('changed')
  with self.assertRaises(ValueError):m.verify_source_evidence(self.report,self.reportdir,self.port)
 def test_missing_pins(self):
  self.report['header_inputs']={}
  with self.assertRaises(ValueError):m.verify_source_evidence(self.report,self.reportdir,self.port)
if __name__=='__main__':unittest.main()
