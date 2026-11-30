#!/usr/bin/env python3.12
"""Offline Go JSON qualification oracle tests: no builds or network."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('builder',Path(__file__).with_name('build-kube-proxy-package.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Evidence(unittest.TestCase):
 def events(self):
  result=[{'Action':'start','Package':m.PF_PACKAGE}]
  for name in sorted(m.P1_TESTS):
   result.extend([{'Action':'run','Package':m.PF_PACKAGE,'Test':name},
                  {'Action':'pass','Package':m.PF_PACKAGE,'Test':name}])
  result.append({'Action':'pass','Package':m.PF_PACKAGE})
  return result
 def log(self,events):return '===> Testing PF package\n'+'\n'.join(json.dumps(e) for e in events)+'\n'
 def test_complete_package_and_named_seventeen(self):
  self.assertEqual(len(m.P1_TESTS),17)
  self.assertEqual(m.verify_go_tests(self.log(self.events())),sorted(m.P1_TESTS))
 def test_missing_named_test_rejected(self):
  events=self.events();name=sorted(m.P1_TESTS)[0]
  with self.assertRaisesRegex(ValueError,'missing'):m.verify_go_tests(self.log([e for e in events if e.get('Test')!=name]))
 def test_skipped_and_failed_tests_or_package_rejected(self):
  for where in (2,-1):
   for action in ('skip','fail'):
    events=self.events();events[where]['Action']=action
    with self.assertRaisesRegex(ValueError,'failure or skip'):m.verify_go_tests(self.log(events))
 def test_package_completion_required(self):
  with self.assertRaisesRegex(ValueError,'missing'):m.verify_go_tests(self.log(self.events()[:-1]))
 def test_started_extra_test_must_complete(self):
  events=self.events();events.insert(-1,{'Action':'run','Package':m.PF_PACKAGE,'Test':'TestOtherExistingPFCase'})
  with self.assertRaisesRegex(ValueError,'incomplete'):m.verify_go_tests(self.log(events))
 def test_extra_existing_package_tests_are_permitted(self):
  events=self.events()
  events[-1:-1]=[{'Action':a,'Package':m.PF_PACKAGE,'Test':'TestExistingPF'} for a in ('run','pass')]
  self.assertIn('TestExistingPF',m.verify_go_tests(self.log(events)))
 def test_zero_tests_wrong_package_and_text_pass_rejected(self):
  for log in ('ok k8s.io/kubernetes/pkg/proxy/pf 0.01s\n',self.log([{'Action':'pass','Package':m.PF_PACKAGE}]),self.log(self.events()).replace(m.PF_PACKAGE,'other/package')):
   with self.assertRaises(ValueError):m.verify_go_tests(log)
 def test_duplicate_and_out_of_order_terminals_rejected(self):
  events=self.events()
  for changed in (events+[events[-1]],events+[events[1]],events[:2]+[events[2],events[2]]+events[3:],events[2:]):
   with self.assertRaises(ValueError):m.verify_go_tests(self.log(changed))
 def test_malformed_json_fails_even_after_success(self):
  with self.assertRaisesRegex(ValueError,'malformed'):m.verify_go_tests(self.log(self.events())+'{"Time": truncated')
 def test_revision_requires_single_literal(self):
  with tempfile.TemporaryDirectory() as directory:
   port=Path(directory)
   for text in ('PORTREVISION=\t7\n','PORTREVISION=6\n'):
    (port/'Makefile').write_text(text);self.assertIn(m.port_revision(port),(6,7))
   (port/'Makefile').write_text('PORTREVISION=7\n')
   self.assertEqual(m.validate_candidate_revision(port,7),7)
   with self.assertRaises(ValueError):m.validate_candidate_revision(port,6)
   (port/'Makefile').write_text('PORTREVISION=6\n')
   with self.assertRaises(ValueError):m.validate_candidate_revision(port,7)
   with self.assertRaises(ValueError):m.validate_candidate_revision(port,6)
   for text in ('PORTREVISION=${CANDIDATE}\n','PORTREVISION=7\nPORTREVISION=6\n',''):
    (port/'Makefile').write_text(text)
    with self.assertRaises(ValueError):m.port_revision(port)

if __name__=='__main__':unittest.main(verbosity=2)
