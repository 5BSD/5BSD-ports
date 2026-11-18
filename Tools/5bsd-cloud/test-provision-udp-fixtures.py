#!/usr/bin/env python3.12
"""Offline provisioning tests: no subprocess, registry, SSH or API access."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value); return value

m = module('provision_udp', Path(__file__).with_name('provision-udp-fixtures.py'))
b = module('builder_tests', Path(__file__).with_name('test-udp-probe-images.py'))

class Fake(m.Provisioner):
    def __init__(self, args, config):
        super().__init__(args, config)
        self.live = {}; self.deleted = []; self.identity = 'b'*64
    def preflight(self):
        self.record['node'] = {'metadata': {'labels': {'kubernetes.io/hostname': 'worker-host'}}}
    def get(self, resource, name): return copy.deepcopy(self.live.get(name))
    def command(self, target, argv, data=None): return self.identity
    def api(self, argv, data=None):
        if argv[0] == 'create':
            pod = copy.deepcopy(data); name = pod['metadata']['name']
            pod['metadata']['uid'] = 'uid-' + name
            pod['spec']['nodeName'] = self.config['node']['name']
            pod['status'] = {'phase': 'Running', 'podIP': '10.244.1.' + str(len(self.live)+2), 'conditions': [{'type': 'Ready', 'status': 'True'}]}
            self.live[name] = pod; return copy.deepcopy(pod)
        if argv[0] == 'delete':
            name = argv[2].split('/')[-1]; self.deleted.append((name, copy.deepcopy(data)))
            if self.live[name]['metadata']['uid'] != data['preconditions']['uid']: raise RuntimeError('UID conflict')
            del self.live[name]; return {}
        raise AssertionError(argv)

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.config = {'namespace': 'cloud-test', 'port': 5353, 'source_port': 41000, 'target': 'freebsd',
                       'images': '/usr/obj/images/images.json', 'image': 'registry:5000/probe@sha256:'+'a'*64,
                       'node': {'name': 'worker', 'uid': 'node-uid', 'proxy_sha256': 'c'*64},
                       'kubeconfig': '/etc/kubernetes/lab.conf',
                       'cp': {'directory': '/usr/obj/cp', 'port': 22240},
                       'worker': {'directory': '/usr/obj/worker', 'port': 22247, 'key': '/usr/obj/key'}}
        self.image = {'reference': self.config['image'], 'binary_sha256': 'b'*64}
        self.lab = Fake(SimpleNamespace(work=self.work, timeout=1), self.config)
    def run_provision(self):
        with patch.object(m, 'image_metadata', return_value=self.image): self.lab.provision()
    def test_ready_fixture_and_valid_api_os_selection(self):
        self.run_provision()
        fixture = json.loads((self.work/'fixture.json').read_text())
        self.assertEqual(fixture['worker']['uid'], 'node-uid')
        self.assertEqual(fixture['client']['binary_sha256'], 'b'*64)
        for item in self.lab.record['pods']:
            spec = item['intent']['spec']
            self.assertNotIn('os', spec); self.assertNotIn('nodeName', spec)
            self.assertEqual(spec['nodeSelector']['kubernetes.io/os'], 'freebsd')
            self.assertFalse(spec['automountServiceAccountToken'])
            self.assertTrue(item['uid'])
    def test_linux_image_does_not_mislabel_actual_worker(self):
        self.config.update(target='linux', runtime_class='linux-jail')
        self.run_provision()
        for item in self.lab.record['pods']:
            self.assertEqual(item['intent']['spec']['runtimeClassName'], 'linux-jail')
            self.assertEqual(item['intent']['spec']['nodeSelector']['kubernetes.io/os'], 'freebsd')
    def test_cleanup_uses_uid_preconditions_only(self):
        self.run_provision(); self.assertTrue(self.lab.cleanup())
        self.assertEqual(len(self.lab.deleted), 3)
        for name, data in self.lab.deleted: self.assertEqual(data['preconditions'], {'uid': 'uid-'+name})
        self.assertFalse((self.work/'fixture.json').exists())
    def test_replacement_and_foreign_label_refused(self):
        self.run_provision()
        first, second = self.lab.record['pods'][:2]
        self.lab.live[first['name']]['metadata']['uid'] = 'replacement'
        self.lab.live[second['name']]['metadata']['labels'][m.LABEL] = 'foreign'
        self.assertFalse(self.lab.cleanup()); self.assertEqual(len(self.lab.deleted), 1)
    def test_uncertain_create_recovers_own_uid(self):
        self.run_provision(); item = self.lab.record['pods'][0]; item['uid'] = None
        self.assertTrue(self.lab.cleanup()); self.assertTrue(item['recovered_uid'])
    def test_failed_identity_cleans_and_retains_failure(self):
        self.lab.identity = 'bad'
        with self.assertRaises(RuntimeError): self.run_provision()
        self.assertEqual(self.lab.record['state'], 'FAIL')
        self.assertEqual(self.lab.record['cleanup_result'], 'PASS')
        self.assertEqual(len(self.lab.deleted), 3)
        self.assertFalse((self.work/'fixture.json').exists())
    def test_uid_replacement_during_identity_collection_fails(self):
        def identity(*args, **kwargs):
            next(iter(self.lab.live.values()))['metadata']['uid'] = 'replacement'; return 'b'*64
        self.lab.command = identity
        with self.assertRaises(RuntimeError): self.run_provision()
        self.assertFalse((self.work/'fixture.json').exists())
        self.assertEqual(self.lab.record['cleanup_result'], 'FAIL')
    def test_digest_validation_and_build_provenance(self):
        builder = b.BuilderTests(); self.addCleanup(builder.doCleanups)
        work, _ = builder.build(udp=True)
        images = work/'images.json'; value = json.loads(images.read_text())
        reference = 'registry:5000/probe@'+value['freebsd']['manifest']
        evidence = m.image_metadata(images, 'freebsd', reference)
        self.assertEqual(evidence['binary_sha256'], value['freebsd']['udp_binary_sha256'])
        for wrong in ('registry/probe:latest', 'registry/probe@sha256:'+'0'*64):
            with self.assertRaises(RuntimeError): m.image_metadata(images, 'freebsd', wrong)
        binary = work/'udp-probe-freebsd'; binary.write_bytes(b'changed')
        with self.assertRaises(RuntimeError): m.image_metadata(images, 'freebsd', reference)
    def test_failed_build_cannot_provision(self):
        builder = b.BuilderTests(); self.addCleanup(builder.doCleanups)
        work, _ = builder.build(udp=True)
        images = work/'images.json'; value = json.loads(images.read_text())
        record = json.loads((work/'build.json').read_text()); record['state'] = 'FAIL'
        (work/'build.json').write_text(json.dumps(record))
        with self.assertRaises(RuntimeError): m.image_metadata(images, 'freebsd', 'r/probe@'+value['freebsd']['manifest'])
    def test_preflight_refuses_wrong_node_uid_or_os(self):
        node = {'metadata': {'uid': 'node-uid', 'labels': {'kubernetes.io/os': 'freebsd', 'kubernetes.io/hostname': 'worker-host'}},
                'spec': {}, 'status': {'nodeInfo': {'operatingSystem': 'freebsd'}, 'conditions': [{'type': 'Ready', 'status': 'True'}]}}
        lab = m.Provisioner(self.lab.args, self.config)
        lab.command = lambda *a, **k: 'c'*64
        lab.get = lambda resource, name: node if resource == 'node' else {'metadata': {'name': name}}
        lab.preflight()
        node['metadata']['uid'] = 'replacement'
        with self.assertRaises(RuntimeError): lab.preflight()
        node['metadata']['uid'] = 'node-uid'; node['status']['nodeInfo']['operatingSystem'] = 'linux'
        with self.assertRaises(RuntimeError): lab.preflight()

    def test_uncertain_create_transport_failure_recovers_and_cleans(self):
        api = self.lab.api
        def uncertain(argv, data=None):
            value = api(argv, data)
            if argv[0] == 'create': raise RuntimeError('transport lost after create')
            return value
        self.lab.api = uncertain
        with self.assertRaises(RuntimeError): self.run_provision()
        self.assertEqual(len(self.lab.deleted), 1)
        self.assertTrue(self.lab.record['pods'][0]['recovered_uid'])
        self.assertEqual(self.lab.record['cleanup_result'], 'PASS')
        self.assertFalse((self.work/'fixture.json').exists())

    def test_delete_race_never_retries_without_uid(self):
        self.run_provision(); api = self.lab.api
        def race(argv, data=None):
            if argv[0] == 'delete':
                self.lab.live[argv[2].split('/')[-1]]['metadata']['uid'] = 'raced'
            return api(argv, data)
        self.lab.api = race
        self.assertFalse(self.lab.cleanup())
        self.assertEqual(len(self.lab.deleted), 3)
        self.assertTrue(all('preconditions' in data for _, data in self.lab.deleted))

    def test_config_constraints(self):
        m.validate(self.config)
        for key, val in [('namespace', '../bad'), ('source_port', 65520), ('target', 'windows')]:
            config = copy.deepcopy(self.config); config[key] = val
            with self.assertRaises(RuntimeError): m.validate(config)
    def test_ssh_uses_strict_credentials_without_export(self):
        lab = m.Provisioner(self.lab.args, self.config)
        result = SimpleNamespace(returncode=0, stdout='{}', stderr='')
        with patch.object(m.subprocess, 'run', return_value=result) as run:
            lab.command('cp', lab.kubectl+['get', 'pods'])
        argv = run.call_args.args[0]
        self.assertIn('StrictHostKeyChecking=yes', argv)
        self.assertIn('IdentitiesOnly=yes', argv)
        self.assertIn('--kubeconfig=/etc/kubernetes/lab.conf', argv[-1])
        self.assertNotIn('config view', argv[-1])

if __name__ == '__main__': unittest.main()
