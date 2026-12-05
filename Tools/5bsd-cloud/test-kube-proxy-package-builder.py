#!/usr/bin/env python3.12
"""Offline Go JSON qualification oracle tests: no builds or network."""
import importlib.util
import json
import re
from pathlib import Path
import tempfile
import unittest
from unittest import mock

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

class CurrentRevision(unittest.TestCase):
 def test_go_environment_uses_staged_header_before_existing_includes(self):
  base=['make','-C','/usr/ports/sysutils/kube-proxy']
  with mock.patch.object(m.subprocess,'check_output',side_effect=[
       '-I/usr/local/include -DPORT_CGO\n',
       'CGO_ENABLED=1 CGO_CFLAGS="-I/usr/obj/stage/usr/include -I/usr/local/include -DPORT_CGO"\n']) as call:
   goenv,cflags=m.current_go_environment(base,{'PATH':'/bin'},Path('/usr/obj/stage/usr/include'))
  self.assertEqual(cflags,'-I/usr/obj/stage/usr/include -I/usr/local/include -DPORT_CGO')
  self.assertLess(goenv.index('/usr/obj/stage/usr/include'),goenv.index('/usr/local/include'))
  self.assertEqual(call.call_args_list[0].args[0][-2:],['-V','CGO_CFLAGS'])
  self.assertEqual(call.call_args_list[1].args[0][-2:],['-V','GO_ENV'])
  self.assertIn('CGO_CFLAGS=-I/usr/obj/stage/usr/include -I/usr/local/include -DPORT_CGO',call.call_args_list[1].args[0])
 def test_go_environment_rejects_missing_cgo_flags(self):
  with mock.patch.object(m.subprocess,'check_output',side_effect=['','GO_ENV=ok\n']):
   with self.assertRaisesRegex(ValueError,'does not contain CGO_CFLAGS'):
    m.current_go_environment(['make'],{'PATH':'/bin'},Path('/usr/obj/stage'))
 def test_staged_pf_header_must_match_current_source(self):
  with tempfile.TemporaryDirectory(dir='/usr/obj') as directory:
   root=Path(directory);header=root/'net/pfvar.h';header.parent.mkdir()
   source=root/'source-pfvar.h'
   abi='struct pfioc_udp_cond { int ticket; };\n#define DIOCUDPSTATECOND 42\n'
   source.write_text(abi);header.write_text(abi)
   self.assertEqual(m.validate_pf_include_root(root,source),(root,header))
   header.write_text(abi+'/* stale staged header */\n')
   with self.assertRaisesRegex(ValueError,'does not match'):
    m.validate_pf_include_root(root,source)
   header.write_text('struct pfvar {};\n')
   with self.assertRaisesRegex(ValueError,'lacks'):
    m.validate_pf_include_root(root,source)
 def test_installed_header_path_is_rejected(self):
  with self.assertRaisesRegex(ValueError,'under /usr/obj'):
   m.validate_pf_include_root('/usr/include',m.PF_SOURCE_HEADER)

 def test_native_udp_cleanup_has_no_legacy_id_kill(self):
  ports=Path(__file__).resolve().parents[2]
  source=(ports/'sysutils/kube-proxy/files/patch-pkg_proxy_pf_udp_service_cleanup_freebsd.go').read_text()
  self.assertNotIn('DIOCKILLSTATES',source)
  bridge=(ports/'sysutils/kube-proxy/files/patch-zz-pkg_proxy_pf_conditional_udp_bridge.go').read_text()
  self.assertIn('DIOCUDPSTATECOND',bridge)
  self.assertIn('FIVEBSD_PF_UDP_CLEANUP',bridge)

 def test_exact_current_revision(self):
  with tempfile.TemporaryDirectory() as directory:
   port=Path(directory)
   for actual,requested,accept in [(14,14,True),(13,14,False),(9,9,False),(14,13,False)]:
    (port/'Makefile').write_text('PORTREVISION='+str(actual)+'\n')
    if accept:self.assertEqual(m.validate_current_revision(port,requested),14)
    else:
     with self.assertRaises(ValueError):m.validate_current_revision(port,requested)
 def test_current_cli_revision_routes_to_normal_port_builder(self):
  with mock.patch.object(m,'build_current',return_value=0) as build:
   with mock.patch('sys.argv',['build-kube-proxy-package.py','--ports','/usr/obj/ports','--work','/usr/obj/work','--expected-portrevision','14']):
    self.assertEqual(m.main(),0)
   build.assert_called_once()
 def test_current_pf_receipt_requires_ipv6_and_dual_stack(self):
  required=m.CURRENT_PF_TESTS
  for name in ('TestDualStackIPv6RulesUseIPv6NodeSource','TestUDPIPv6ServiceCleanupReconcile','TestUDPIPv6OutboundAndCrossFamilyPreservation','TestUDPIPv4MappedLoopbackNotFrontend'):self.assertIn(name,required)
  for name in ('TestDeletedServiceHistoricalFrontendUsesNoRulesAndRetiredOwner','TestUDPConditionalTransactionAEmptyBAndSameFDTicket','TestUDPGenerationJournalTransitionsAndRecovery'):self.assertIn(name,required)
  events=[{'Action':'start','Package':m.PF_PACKAGE}]
  for name in sorted(required):events.extend([{'Action':'run','Package':m.PF_PACKAGE,'Test':name},{'Action':'pass','Package':m.PF_PACKAGE,'Test':name}])
  events.append({'Action':'pass','Package':m.PF_PACKAGE})
  log=lambda rows:'\n'.join(json.dumps(e) for e in rows)+'\n'
  self.assertEqual(m.current_test_receipt(log(events),m.PF_PACKAGE,required),sorted(required))
  missing='TestDualStackIPv6RulesUseIPv6NodeSource'
  with self.assertRaises(ValueError):m.current_test_receipt(log([e for e in events if e.get('Test')!=missing]),m.PF_PACKAGE,required)
  events[2]['Action']='skip'
  with self.assertRaises(ValueError):m.current_test_receipt(log(events),m.PF_PACKAGE,required)

 def test_conditional_patch_new_file_hunk_counts_are_complete(self):
  ports=Path(__file__).resolve().parents[2]
  lines=(ports/'sysutils/kube-proxy/files/patch-zz-pkg_proxy_pf_conditional_udp_bridge.go').read_text().splitlines()
  for target,line in enumerate(lines):
   if not line.startswith('+++ pkg/'):
    continue
   match=re.fullmatch(r'@@ -0,0 \+1,(\d+) @@',lines[target+1])
   if not match:
    continue
   end=next(i for i in range(target+2,len(lines)) if lines[i].startswith('--- '))
   added=sum(item.startswith('+') for item in lines[target+2:end])
   self.assertEqual(int(match.group(1)),added,line)

if __name__=='__main__':unittest.main(verbosity=2)
