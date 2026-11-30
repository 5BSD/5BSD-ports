#!/usr/bin/env python3.12
"""Test the actual guest DNS assertion with mocked nslookup output."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('guest-native-linux-workload-probe.sh')
NAME='kubernetes.default.svc.cluster.local'
IP='10.97.0.1'

class DNSProbe(unittest.TestCase):
 def run_probe(self, response, lookup_exit=0):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);bin=root/'bin';bin.mkdir();fixture=root/'output';fixture.write_text(response)
   for command,body in {'nslookup':'cat "$FIXTURE"\nexit "$LOOKUP_EXIT"\n','sleep':'exit 0\n'}.items():
    f=bin/command;f.write_text('#!/bin/sh\n'+body);f.chmod(0o700)
   source=SCRIPT.read_text().split('\ncheck_dns kubernetes.default.svc.cluster.local',1)[0]
   source+='\ncheck_dns "$QUERY" "$EXPECTED"\n'
   env={**os.environ,'PATH':str(bin)+':'+os.environ['PATH'],'FIXTURE':str(fixture),'DNS_OUTPUT':str(root/'dns'),'QUERY':NAME,'EXPECTED':IP,'LOOKUP_EXIT':str(lookup_exit)}
   return subprocess.run(['sh','-c',source],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10).returncode
 def test_real_output_format(self):
  self.assertEqual(self.run_probe('Server: 10.97.0.10\nAddress: 10.97.0.10:53\n\nName: '+NAME+'\nAddress: '+IP+'\n'),0)
 def test_failed_lookup_with_answer_is_rejected(self):
  self.assertNotEqual(self.run_probe('Name: '+NAME+'\nAddress: '+IP+'\n',1),0)
 def test_expected_address_only_as_resolver(self):
  self.assertNotEqual(self.run_probe('Server: '+IP+'\nAddress: '+IP+'\n** server cannot find name: NXDOMAIN\n'),0)
 def test_unrelated_answer_rejected(self):
  self.assertNotEqual(self.run_probe('Name: other.example\nAddress: '+IP+'\n'),0)
 def test_wrong_address_rejected(self):
  self.assertNotEqual(self.run_probe('Name: '+NAME+'\nAddress: 10.0.0.4\n'),0)
 def test_fqdn_case_insensitive_and_terminal_dot(self):
  self.assertEqual(self.run_probe('Name: '+NAME.upper()+'.\nAddress: '+IP+'\n'),0)
 def test_target_address_after_different_name_rejected(self):
  self.assertNotEqual(self.run_probe('Name: '+NAME+'\nAddress: 10.0.0.4\nName: unrelated\nAddress: '+IP+'\n'),0)
if __name__=='__main__':unittest.main()
