import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).parent
# The test uses a local copy of the producer; see the test setup instructions.
LOCAL_PRODUCER = HERE / 'prepare-native-cluster-pki.py'

class ProducerConsumerContract(unittest.TestCase):
    def test_actual_producer_receipt_consumed_and_omission_rejected(self):
        spec = importlib.util.spec_from_file_location('native_config_test', HERE / 'test-native-control-config.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        fixture = module.ConfigGuards('test_good_manifests')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        names = json.loads((HERE / 'producer-credential-paths.json').read_text())
        self.assertEqual(len(names), len(set(names)))
        # Extend the same fake binary used by the consumer with producer phases.
        original = fixture.fake.read_text()
        prefix = '''#!/usr/local/bin/python3.12
import json,os,pathlib,sys
args=sys.argv[1:]
if args[:2] == ['config','validate']:
 sys.exit(0)
if args[:3] == ['init','phase','certs']:
 cfg=pathlib.Path(args[args.index('--config')+1]).read_text().split('\\n---\\n')
 root=pathlib.Path(json.loads(cfg[1])['certificatesDir'])
 for name in json.loads(pathlib.Path(os.environ['CREDENTIAL_NAMES']).read_text()):
  if name.startswith('pki/') and name != os.environ.get('OMIT_CREDENTIAL'):
   p=root/pathlib.Path(name).relative_to('pki');p.parent.mkdir(parents=True,exist_ok=True);p.write_text('synthetic '+name+'\\n')
   if os.environ.get('BAD_KEY_MODE') and name == 'pki/ca.key': p.chmod(0o644)
 sys.exit(0)
if args[:3] == ['init','phase','kubeconfig']:
 root=pathlib.Path(args[args.index('--kubeconfig-dir')+1])
 for name in json.loads(pathlib.Path(os.environ['CREDENTIAL_NAMES']).read_text()):
  if name.startswith('kubeconfig/') and name != os.environ.get('OMIT_CREDENTIAL'):
   (root/pathlib.Path(name).name).write_text('synthetic '+name+'\\n')
 sys.exit(0)
'''
        fixture.fake.write_text(prefix + original.split('\n', 1)[1])
        tools = fixture.d / 'tools'; tools.mkdir()
        openssl = tools / 'openssl'
        openssl.write_text('#!/bin/sh\nif [ "$1" = x509 ] && [ -z "$BAD_SAN" ]; then printf "IP Address:172.30.56.1\\n"; fi\nexit 0\n')
        openssl.chmod(0o700)
        env = {**os.environ, 'PATH': str(tools) + ':' + os.environ['PATH'],
               'FIXTURES': str(fixture.fixtures), 'CREDENTIAL_NAMES': str(HERE / 'producer-credential-paths.json')}
        # Adapt only the absolute work-root restriction to the private test tree.
        producer = fixture.d / 'producer.py'
        producer.write_text(LOCAL_PRODUCER.read_text().replace("is_relative_to('/usr/obj')", 'is_relative_to(' + repr(str(fixture.d)) + ')'))
        output = fixture.d / 'produced'
        digest = hashlib.sha256(fixture.fake.read_bytes()).hexdigest()
        run = subprocess.run([sys.executable, str(producer), '--work', str(output), '--kubeadm', str(fixture.fake), '--sha256', digest], env=env, text=True, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        report = json.loads((output / 'result.json').read_text())
        self.assertEqual(report['result'], 'PREPARED')
        self.assertEqual(set(report['credential_file_hashes']), set(names))
        def consume(work):
            return subprocess.run([sys.executable, str(fixture.runner), '--work', str(work), '--pki', str(output), '--kubeadm', str(fixture.fake)], env=env, text=True, capture_output=True, timeout=30)
        accepted = consume(fixture.d / 'accepted')
        self.assertEqual(accepted.returncode, 0, accepted.stderr + accepted.stdout)
        # A second producer run omits a real output, so its own receipt omits it.
        omitted = fixture.d / 'produced-omitted'
        omit_env = {**env, 'OMIT_CREDENTIAL': 'pki/sa.pub'}
        run = subprocess.run([sys.executable, str(producer), '--work', str(omitted), '--kubeadm', str(fixture.fake), '--sha256', digest], env=omit_env, text=True, capture_output=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        incomplete = json.loads((omitted / 'result.json').read_text())
        self.assertNotIn('pki/sa.pub', incomplete['credential_file_hashes'])
        rejected_work = fixture.d / 'rejected'
        rejected = subprocess.run([sys.executable, str(fixture.runner), '--work', str(rejected_work), '--pki', str(omitted), '--kubeadm', str(fixture.fake)], env=env, text=True, capture_output=True, timeout=30)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn('missing required native control-plane credentials', rejected.stderr)
        self.assertFalse(rejected_work.exists())
        # All three producer checks must work under normal and optimized Python.
        for optimized in (False, True):
            for label, mutation, message in (
                ('san', {'BAD_SAN': '1'}, 'missing advertised IP SAN'),
                ('config', {'OMIT_CREDENTIAL': 'kubeconfig/admin.conf'}, 'unexpected kubeconfig set'),
                ('mode', {'BAD_KEY_MODE': '1'}, 'credential mode'),
            ):
                with self.subTest(optimized=optimized, scenario=label):
                    work = fixture.d / (label + ('-opt' if optimized else '-normal'))
                    command = [sys.executable] + (['-O'] if optimized else []) + [str(producer), '--work', str(work), '--kubeadm', str(fixture.fake), '--sha256', digest]
                    failed = subprocess.run(command, env={**env, **mutation}, text=True, capture_output=True, timeout=30)
                    self.assertNotEqual(failed.returncode, 0)
                    result = json.loads((work / 'result.json').read_text())
                    self.assertEqual(result['result'], 'FAIL')
                    self.assertIn(message, result['error'])


if __name__ == '__main__':
    unittest.main()
