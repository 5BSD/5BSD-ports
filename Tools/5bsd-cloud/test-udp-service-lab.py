#!/usr/bin/env python3.12
"""Offline sequencing and UID-safe cleanup tests; no SSH, sockets or PF access."""
import copy
import io
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import shlex
import sys
import threading
import time

spec = importlib.util.spec_from_file_location('udp_lab', Path(__file__).with_name('check-udp-service-lab.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


def fixture():
    return {'namespace': 'cloud-test', 'port': 5353, 'source_port': 41000,
            'client': {'name': 'client', 'uid': 'client-uid', 'executable': '/udp-probe', 'binary_sha256': 'b' * 64},
            'backend_a': {'name': 'server-a', 'uid': 'a-uid'},
            'backend_b': {'name': 'server-b', 'uid': 'b-uid'},
            'worker': {'name': 'worker', 'uid': 'worker-uid', 'proxy_sha256': 'a' * 64}}


def args(work):
    return SimpleNamespace(work=work, kubeconfig='/etc/kubernetes/lab.kubeconfig',
                           control_plane=work, worker=work, worker_key=work/'key', cp_port=22245,
                           worker_port=22247, probe_timeout=10, command_timeout=180, converge_timeout=180)


def drops(count=0):
    return '\n'.join('block drop ' + d + ' quick inet proto udp from any to 10.96.0.20 port = 5353\n'
                     + ' [ Evaluations: 1 Packets: ' + str(count) + ' Bytes: 64 ]' for d in ('in', 'out'))


class FakeClient:
    def __init__(self, lab, port): self.lab, self.source_port = lab, port
    def probe(self, phase, expect, tag=None):
        self.lab.trace.append(('probe', phase, self.source_port))
        result = 'PASS'
        if self.lab.retained and phase == 'B-persistent': result = 'FAIL'
        if expect == 'timeout':
            if self.lab.retained and phase.endswith('persistent'):
                result = 'FAIL'
            elif self.lab.count_drops:
                self.lab.counter += 1
        value = {'phase': phase, 'result': result}
        self.lab.report['probes'].append(value)
        return value
    def close(self): self.lab.trace.append(('close', self.source_port))


class SequenceLab(m.Lab):
    def __init__(self, a):
        super().__init__(a, fixture())
        self.trace, self.counter = [], 0
        self.retained, self.count_drops, self.fail_control = False, True, False
    def start_flow(self, client):
        # Deterministic phase/ownership tests use a barrier adapter; the real
        # worker protocol and scheduling are exercised separately below.
        class Flow:
            def stage(self, *a): pass
            def probe(self, *a): return client.probe(*a)
            def finish(self): return {'result': 'PASS', 'state_invalidation_verified': False}
        return Flow()
    def retained_snapshot(self,label,baseline,source_port=None,backend_role='backend_a'):
        return self.state_snapshot(label)
    def preflight(self): self.trace.append(('preflight',))
    def provision(self): self.destination = '10.96.0.20'; self.trace.append(('provision',))
    def converge(self, role): self.trace.append(('converge', role))
    def set_endpoint(self, role): self.trace.append(('endpoint', role))
    def controls(self, phase, port_base):
        self.trace.append(('controls', phase))
        if self.fail_control and phase == 'empty-after': raise RuntimeError('TCP control failed')
    def rules(self, label): return drops(self.counter)
    def new_client(self, destination, source_port):
        client = FakeClient(self, source_port); self.clients.append(client); return client
    def cleanup(self):
        self.trace.append(('cleanup',))
        for client in self.clients: client.close()


class CleanupLab(m.Lab):
    def __init__(self, a):
        super().__init__(a, fixture()); self.calls = []; self.current = None; self.replacement = None
    def get(self, resource, name): return copy.deepcopy(self.current)
    def api(self, argv, data=None, label='api'):
        self.calls.append((argv, data))
        if self.replacement:
            raise RuntimeError('API UID precondition failed')
        self.current = None
        return {'kind': 'Status', 'status': 'Success'}
    def own(self, uid='uid-1', known=True):
        self.objects.append({'resource': 'endpointslice', 'name': 'owned', 'uid': uid if known else None})
        self.current = {'metadata': {'name': 'owned', 'uid': uid, 'labels': {m.RUN_LABEL: self.run_id}}}


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.work = Path(self.temp.name)
    def tearDown(self): self.temp.cleanup()

    def test_complete_sequence_keeps_one_persistent_client(self):
        lab = SequenceLab(args(self.work)); report = lab.run()
        self.assertEqual(report['result'], 'PASS')
        self.assertFalse(report['state_invalidation_verified'])
        self.assertEqual(report['traffic_result'], 'PASS')
        self.assertTrue(all(not p['per_probe_counter_attribution_verified'] for p in report['phases']))
        probes = [e for e in lab.trace if e[0] == 'probe' and e[1] != 'A-continuity-established']
        self.assertEqual([p[1] for p in probes], ['A-persistent', 'A-fresh', 'empty-persistent-0', 'empty-fresh', 'B-persistent', 'B-fresh'])
        self.assertEqual([p[2] for p in probes[::2]], [41000, 41000, 41000])
        self.assertEqual([p[2] for p in probes[1::2]], [41001, 41002, 41003])
        for phase in ('A', 'empty', 'B'):
            self.assertLess(lab.trace.index(('controls', phase + '-before')), lab.trace.index(('probe', phase + ('-persistent-0' if phase=='empty' else '-persistent'), 41000)))
            self.assertGreater(lab.trace.index(('controls', phase + '-after')), lab.trace.index(('probe', phase + ('-persistent-0' if phase=='empty' else '-persistent'), 41000)))
        self.assertEqual([e for e in lab.trace if e[0] == 'endpoint'], [('endpoint', None), ('endpoint', 'backend_b')])

    def test_retained_mapping_failure_continues_to_replacement(self):
        lab = SequenceLab(args(self.work)); lab.retained = True
        report = lab.run()
        self.assertEqual(report['result'], 'FAIL')
        self.assertEqual([p['phase'] for p in report['phases']], ['A', 'empty', 'B'])
        self.assertEqual(report['phases'][2]['result'], 'FAIL')
        self.assertEqual(report['phases'][1]['result'], 'PASS')

    def test_timeout_without_drop_counters_cannot_pass(self):
        lab = SequenceLab(args(self.work)); lab.count_drops = False
        report = lab.run()
        self.assertEqual(report['result'], 'FAIL')
        self.assertEqual(report['phases'][1]['result'], 'FAIL')

    def test_failed_control_aborts_and_cleans(self):
        lab = SequenceLab(args(self.work)); lab.fail_control = True
        report = lab.run()
        self.assertEqual(report['result'], 'FAIL')
        self.assertIn('TCP control failed', report['error'])
        self.assertIn(('cleanup',), lab.trace)
        self.assertNotIn(('endpoint', 'backend_b'), lab.trace)

    def test_cleanup_uses_atomic_uid_precondition(self):
        lab = CleanupLab(args(self.work)); lab.own(); lab.cleanup()
        argv, data = lab.calls[0]
        self.assertEqual(argv, ['delete', '--raw', '/apis/discovery.k8s.io/v1/namespaces/cloud-test/endpointslices/owned', '-f', '-'])
        self.assertEqual(data['preconditions'], {'uid': 'uid-1'})
        self.assertTrue(lab.report['cleanup'][0]['deleted_with_uid_precondition'])

    def test_cleanup_refuses_foreign_label(self):
        lab = CleanupLab(args(self.work)); lab.own()
        lab.current['metadata']['labels'][m.RUN_LABEL] = 'foreign'; lab.cleanup()
        self.assertEqual(lab.calls, []); self.assertEqual(lab.report['result'], 'FAIL')

    def test_cleanup_refuses_replacement_uid(self):
        lab = CleanupLab(args(self.work)); lab.own()
        lab.current['metadata']['uid'] = 'replacement'; lab.cleanup()
        self.assertEqual(lab.calls, []); self.assertEqual(lab.report['result'], 'FAIL')

    def test_uncertain_create_recovers_only_owned_label_and_name(self):
        lab = CleanupLab(args(self.work)); lab.own(known=False); lab.cleanup()
        self.assertEqual(lab.objects[0]['uid'], 'uid-1')
        self.assertTrue(lab.objects[0]['uid_recovered_after_uncertain_create'])
        self.assertEqual(lab.calls[0][1]['preconditions'], {'uid': 'uid-1'})

    def test_delete_race_is_not_retried_without_uid(self):
        lab = CleanupLab(args(self.work)); lab.own(); lab.replacement = True; lab.cleanup()
        self.assertEqual(len(lab.calls), 1)
        self.assertEqual(lab.calls[0][1]['preconditions'], {'uid': 'uid-1'})
        self.assertEqual(lab.report['result'], 'FAIL')

    def test_absent_object_needs_no_delete(self):
        lab = CleanupLab(args(self.work)); lab.own(); lab.current = None; lab.cleanup()
        self.assertEqual(lab.calls, []); self.assertTrue(lab.report['cleanup'][0]['absent'])

    def test_only_exact_udp_drop_counters_count(self):
        self.assertEqual(m.drop_packets(drops(4), '10.96.0.20', 5353), 8)
        for wrong in (drops(4).replace('proto udp', 'proto tcp'), drops(4).replace('port = 5353', 'port = 5354'),
                      drops(4).replace('10.96.0.20', '10.96.0.200'), drops(4).replace('Packets: 4', 'Bytes: 4')):
            with self.assertRaises(RuntimeError): m.drop_packets(wrong, '10.96.0.20', 5353)

    def test_counter_parser_rejects_duplicate_direction(self):
        with self.assertRaises(RuntimeError): m.drop_packets(drops(1) + '\n' + drops(1), '10.96.0.20', 5353)

    def test_endpoint_rule_parser_matches_exact_addresses_ports_protocol(self):
        rule = 'match in inet proto udp from any to 10.96.0.20 port = 5353 rdr-to 10.244.1.9 port 5353 round-robin'
        self.assertTrue(m.endpoint_rules(rule, '10.96.0.20', 5353, '10.244.1.9', 5353))
        for wrong in (rule.replace('proto udp', 'proto tcp'), rule.replace('10.244.1.9 ', '10.244.1.99 '), rule.replace('port = 5353', 'port = 5354')):
            self.assertFalse(m.endpoint_rules(wrong, '10.96.0.20', 5353, '10.244.1.9', 5353))

    def test_fixture_validation(self):
        m.validate_fixture(fixture())
        f = fixture(); f['backend_b']['name'] = f['backend_a']['name']
        with self.assertRaises(RuntimeError): m.validate_fixture(f)

    def test_client_rejects_inconsistent_pass_or_changed_tuple(self):
        for change in ({'observed': 'unexpected_reply'}, {'source': ['10.244.1.6', 41000]}, {'tag': 'B'}):
            lab = CleanupLab(args(self.work))
            lab.pods = {'client': {'status': {'podIP': '10.244.1.5'}}}
            client = object.__new__(m.Client)
            client.lab = lab; client.source_port = 41000
            client.destination = '10.96.0.20'; client.port = 5353
            client.proc = SimpleNamespace(stdin=io.BytesIO()); client.records = []
            result = {'phase': 'phase', 'expect': 'reply', 'source': ['10.244.1.5', 41000],
                      'destination': ['10.96.0.20', 5353], 'token': 'a' * 32,
                      'observed': 'reply', 'tag': 'A', 'result': 'PASS'}
            result.update(change)
            client.line = lambda timeout: result
            with self.assertRaises(RuntimeError): client.probe('phase', 'reply', 'A')
            self.assertEqual(lab.report['probes'], [result])

    def nodeport_lab(self):
        a = args(self.work); a.service_type = 'NodePort'; a.node_ip = '172.30.55.2'
        lab = CleanupLab(a); lab.node_ip = a.node_ip
        return lab

    def nodeport_service(self):
        return {'spec': {'type': 'NodePort', 'clusterIP': '10.96.0.20', 'externalTrafficPolicy': 'Cluster',
                         'ports': [{'name': 'udp', 'protocol': 'UDP', 'port': 5353, 'targetPort': 5353, 'nodePort': 32053},
                                   {'name': 'tcp', 'protocol': 'TCP', 'port': 5353, 'targetPort': 5353, 'nodePort': 32054}]}}

    def test_nodeport_uses_allocated_ports_and_preserves_direct_backend_port(self):
        lab = self.nodeport_lab(); lab.configure_frontends(self.nodeport_service())
        self.assertEqual((lab.destination, lab.udp_port, lab.tcp_port), ('172.30.55.2', 32053, 32054))
        self.assertFalse(lab.report['frontends']['nodeport_ports_same_number'])
        with patch.object(m, 'Client') as client:
            lab.new_client(lab.destination, 41000)
            self.assertEqual(client.call_args.args[2], 32053)
            lab.new_client('10.244.1.9', 41010)
            self.assertEqual(client.call_args.args[2], 5353)
        calls = []
        def command(where, argv, **kwargs):
            calls.append(argv); return argv[argv.index('--token')+1]
        lab.command = command
        for address in (lab.destination, lab.cluster_ip, '10.244.1.9'): lab.tcp('control', address)
        self.assertEqual([c[c.index('--port')+1] for c in calls], ['32054', '5353', '5353'])

    def test_nodeport_provision_requests_allocation_and_records_returned_frontends(self):
        lab = self.nodeport_lab(); created = []
        def create(resource, obj):
            created.append(copy.deepcopy(obj))
            response = copy.deepcopy(obj)
            if resource == 'service': response['spec'].update(self.nodeport_service()['spec'])
            return {'created': response, 'uid': 'owned-'+resource}
        lab.create = create; lab.backend = lambda role: {'addresses': ['10.244.1.6']}
        lab.provision()
        self.assertEqual(created[0]['spec']['type'], 'NodePort')
        self.assertEqual(created[0]['spec']['externalTrafficPolicy'], 'Cluster')
        self.assertTrue(all('nodePort' not in port for port in created[0]['spec']['ports']))
        self.assertEqual(lab.udp_port, 32053); self.assertEqual(lab.tcp_port, 32054)
        self.assertEqual([obj['kind'] for obj in created], ['Service', 'EndpointSlice', 'EndpointSlice'])

    def test_nodeport_controls_keep_clusterip_same_port_and_reject_policy_drift(self):
        lab = self.nodeport_lab(); service = self.nodeport_service(); lab.configure_frontends(service)
        lab.check_pods = lambda: None
        lab.pods = {'backend_a': {'status': {'podIP': '10.244.1.6'}}, 'backend_b': {'status': {'podIP': '10.244.1.7'}}}
        lab.fresh = lambda *a: {'result': 'PASS'}
        calls = []; lab.tcp = lambda phase, destination: calls.append(destination)
        lab.controls('control', 41010)
        self.assertEqual(calls, ['10.244.1.6', '172.30.55.2', '10.96.0.20'])
        service['metadata'] = {'uid': 'service-uid', 'labels': {m.RUN_LABEL: lab.run_id}}
        lab.objects = [{'resource': 'service', 'name': 'owned', 'uid': 'service-uid'}]
        lab.get = lambda *a: service
        service['spec']['externalTrafficPolicy'] = 'Local'
        with self.assertRaises(RuntimeError): lab.controls('changed', 41010)

    def test_nodeport_rejects_local_policy_and_missing_allocations(self):
        for change in ('local', 'missing', 'wrong-protocol', 'target'):
            lab = self.nodeport_lab(); obj = self.nodeport_service()
            if change == 'local': obj['spec']['externalTrafficPolicy'] = 'Local'
            if change == 'missing': del obj['spec']['ports'][0]['nodePort']
            if change == 'wrong-protocol': obj['spec']['ports'][1]['protocol'] = 'UDP'
            if change == 'target': obj['spec']['ports'][0]['targetPort'] = 5354
            with self.assertRaises(RuntimeError): lab.configure_frontends(obj)

    def test_nodeport_counters_exclude_clusterip_tcp_other_ports_and_source_classes(self):
        rules = drops(7).replace('10.96.0.20', '172.30.55.2').replace('5353', '32053')
        other = drops(1000) + '\n' + rules.replace('32053', '32054') + '\n' + rules.replace('proto udp', 'proto tcp')
        self.assertEqual(m.drop_packets(rules+'\n'+other, '172.30.55.2', 32053), 14)
        for source in ('<local_sources>', '! <local_sources>'):
            with self.assertRaises(RuntimeError): m.drop_packets(rules.replace('from any', 'from '+source), '172.30.55.2', 32053)
            rule = 'match in inet proto udp from '+source+' to 172.30.55.2 port = 32053 rdr-to 10.244.1.9 port 5353'
            self.assertFalse(m.endpoint_rules(rule, '172.30.55.2', 32053, '10.244.1.9', 5353))

    def test_nodeport_sequence_keeps_source_tuple_and_requires_selected_drop_counters(self):
        a = args(self.work); a.service_type = 'NodePort'
        lab = SequenceLab(a)
        def provision(): lab.destination = '172.30.55.2'; lab.udp_port = 32053; lab.tcp_port = 32054
        lab.provision = provision
        lab.rules = lambda label: drops(lab.counter).replace('10.96.0.20', lab.destination).replace('5353', str(lab.udp_port))
        report = lab.run(); self.assertEqual(report['result'], 'PASS')
        self.assertIn('external reachability not tested', report['scope'])
        self.assertEqual([p[2] for p in lab.trace if p[0] == 'probe' and p[1] != 'A-continuity-established'][::2], [41000]*3)
        lab = SequenceLab(a); lab.provision = lambda: (setattr(lab, 'destination', '172.30.55.2'), setattr(lab, 'udp_port', 32053))
        # ClusterIP counter growth cannot qualify the selected NodePort.
        self.assertEqual(lab.run()['result'], 'FAIL')

    def test_nodeport_preflight_checks_registered_and_real_worker_address(self):
        lab = self.nodeport_lab(); lab.args.state_collector='/tmp/5bsd-pf-state-owned/collector'
        node = {'metadata': {'uid': 'worker-uid'}, 'status': {'nodeInfo': {'operatingSystem': 'freebsd'},
                'conditions': [{'type': 'Ready', 'status': 'True'}], 'addresses': [{'type': 'InternalIP', 'address': '172.30.55.2'}]}}
        lab.get = lambda *a: node
        lab.check_pods = lambda: None
        lab.pods = {'client': {'spec': {'nodeName': 'worker'}, 'status': {'podIP': '10.244.1.5'}},
                    'backend_a': {'status': {'podIP': '10.244.1.6'}}, 'backend_b': {'status': {'podIP': '10.244.1.7'}}}
        interface = ['inet 172.30.55.2 netmask 0xffffff00']
        def command(target, argv, **kwargs):
            if argv[0] == 'sha256': return 'a'*64
            if argv[0] == 'sysctl': return '1'
            if argv[0] == 'pfctl': return 'Status: Enabled'
            if argv[0] == 'ifconfig': return interface[0]
            if argv[-1] == 'identity': return 'b'*64
            return ''
        lab.command = command; lab.preflight()
        self.assertEqual(lab.report['traffic']['origin'], 'local-worker-pod')
        self.assertFalse(lab.report['traffic']['external_reachability_tested'])
        interface[0] = 'inet 172.30.55.20 netmask 0xffffff00'
        with self.assertRaises(RuntimeError): lab.preflight()
        interface[0] = 'inet 172.30.55.2 netmask 0xffffff00'; node['status']['addresses'] = []
        with self.assertRaises(RuntimeError): lab.preflight()

    def test_static_client_command_and_lifetime(self):
        lab = CleanupLab(args(self.work))
        lab.pods = {'client': {'status': {'podIP': '10.244.1.5'}}}
        with patch.object(m.subprocess, 'Popen', return_value=MagicMock()) as spawn, patch.object(m.selectors, 'DefaultSelector'), patch.object(m, 'BoundedDiagnostics'):
            m.Client(lab, '10.96.0.20', 5353, 41000)
        argv = shlex.split(spawn.call_args.args[0][-1])
        self.assertEqual(argv[argv.index('--') + 1:argv.index('--') + 3], ['/udp-probe', 'client'])
        self.assertEqual(argv[argv.index('--lifetime') + 1], '1800')
        self.assertEqual(argv[argv.index('--source-port') + 1], '41000')
        self.assertNotIn('python', ' '.join(argv))

    def test_tcp_control_requires_backend_a_identity(self):
        lab = CleanupLab(args(self.work)); calls = []
        def command(where, argv, **kwargs):
            calls.append(argv)
            return argv[argv.index('--token') + 1] + '\n'
        lab.command = command
        lab.tcp('control', '10.96.0.20')
        argv = calls[0]
        self.assertIn('/udp-probe', argv); self.assertIn('tcp-client', argv)
        self.assertEqual(argv[argv.index('--tag') + 1], 'A')
        self.assertEqual(argv[argv.index('--lifetime') + 1], '1800')
        lab.command = lambda *a, **k: 'wrong-token'
        with self.assertRaises(RuntimeError): lab.tcp('bad-control', '10.96.0.20')

    def test_static_fixture_path_and_hash_required(self):
        for field, value in [('executable', 'udp-probe'), ('binary_sha256', 'bad')]:
            f = fixture(); f['client'][field] = value
            with self.assertRaises(RuntimeError): m.validate_fixture(f)

    def test_ssh_preserves_credentials_on_control_plane(self):
        lab = CleanupLab(args(self.work)); command = lab.ssh('cp', lab.kubectl + ['get', 'pods'])
        self.assertIn('StrictHostKeyChecking=yes', command)
        self.assertIn('IdentitiesOnly=yes', command)
        self.assertIn('--kubeconfig=/etc/kubernetes/lab.kubeconfig', command[-1])
        self.assertNotIn('config view', command[-1])



class FlowTests(unittest.TestCase):
    def client(self, behavior=None):
        class Client:
            def __init__(self):
                self.calls = []
                self.lab = SimpleNamespace(args=SimpleNamespace(command_timeout=1), evidence=lambda *a: None)
            def probe(self, phase, expect, tag=None, record=True):
                self.calls.append((threading.get_ident(), phase, record))
                if behavior and phase != 'connection-warmup': return behavior(phase, expect, tag)
                return {'result': 'PASS', 'observed': expect, 'phase': phase}
        return Client()

    def flow(self, client, **kwargs):
        flow = m.ContinuousFlow(client, **kwargs)
        flow.establish()
        return flow

    def test_background_runs_during_controls_with_one_protocol_owner(self):
        client = self.client(); flow = self.flow(client, interval=.01, max_gap=1)
        try:
            flow.stage('A', 'reply', 'A')
            self.assertEqual(flow.probe('A-persistent', 'reply', 'A')['result'], 'PASS')
            deadline = time.monotonic() + 1
            while len(client.calls) < 3 and time.monotonic() < deadline: time.sleep(.01)
            flow.stage('transition'); flow.probe('transition', 'reply', 'A')
            flow.stage('empty', 'timeout', None); flow.probe('empty-persistent-0', 'timeout')
        finally: result = flow.finish()
        self.assertEqual(result['result'], 'PASS')
        self.assertGreaterEqual(len(client.calls), 5)
        self.assertEqual(len({r[0] for r in client.calls}), 1)
        self.assertNotEqual(client.calls[0][0], threading.get_ident())
        self.assertTrue(all(not r[2] for r in client.calls))
        self.assertFalse(result['state_invalidation_verified'])
        self.assertTrue(any(not r['qualifying'] for r in result['records']))

    def test_wrong_tag_after_convergence_fails_even_if_explicit_probe_passes(self):
        client = self.client(lambda p,e,t: {'observed': 'reply', 'result': 'FAIL' if p.startswith('flow-') else 'PASS'})
        flow = self.flow(client, interval=.01, max_gap=1)
        flow.stage('B', 'reply', 'B')
        deadline = time.monotonic() + 1
        while not flow.records and time.monotonic() < deadline: time.sleep(.01)
        self.assertEqual(flow.finish()['result'], 'FAIL')

    def test_transition_mismatch_is_evidence_not_steady_state_failure(self):
        client = self.client(lambda *a: {'observed': 'reply', 'result': 'FAIL'})
        flow = self.flow(client, interval=1, max_gap=1)
        flow.probe('transition', 'timeout')
        self.assertEqual(flow.finish()['result'], 'PASS')

    def test_protocol_error_in_transition_is_not_ignored(self):
        client = self.client(lambda *a: {'observed': 'unexpected_reply', 'result': 'FAIL'})
        flow = self.flow(client, interval=1)
        with self.assertRaisesRegex(RuntimeError, 'transport/protocol'): flow.probe('transition', 'reply', 'A')
        self.assertEqual(flow.finish()['result'], 'FAIL')

    def test_slow_first_actual_probe_rejected_with_evidence(self):
        flow = self.flow(self.client(), interval=1, max_gap=5)
        flow.observation_clock = iter([100, 106]).__next__
        with self.assertRaisesRegex(RuntimeError, 'gap'): flow.probe('A', 'reply', 'A')
        result = flow.finish()
        self.assertEqual(result['result'], 'FAIL'); self.assertEqual(len(result['records']), 1)
        self.assertIn('response_finished_monotonic', result['records'][0])

    def test_record_limit_and_transport_exception_fail_closed(self):
        flow = self.flow(self.client(), interval=1, limit=1)
        flow.probe('one', 'reply', 'A')
        with self.assertRaisesRegex(RuntimeError, 'record limit'): flow.probe('two', 'reply', 'A')
        self.assertEqual(flow.finish()['result'], 'FAIL')
        def broken(*a): raise OSError('SSH EOF')
        flow = self.flow(self.client(broken), interval=1)
        with self.assertRaises(OSError): flow.probe('one', 'reply', 'A')
        self.assertEqual(flow.finish()['result'], 'FAIL')


    def test_slow_connection_warmup_not_counted_as_continuity(self):
        flow = m.ContinuousFlow(self.client(), interval=1, max_gap=5)
        flow.observation_clock = iter([0, 10, 10, 10.1]).__next__
        flow.establish()
        flow.stage('A', 'reply', 'A'); flow.probe('first-real', 'reply', 'A')
        result = flow.finish()
        self.assertEqual(result['result'], 'PASS')
        self.assertEqual(result['connection_establishment']['establishment_seconds'], 10)
        self.assertFalse(result['connection_establishment']['qualifying'])
        self.assertEqual(len(result['records']), 1)
        self.assertLess(result['maximum_send_gap_upper_bound_seconds'], 5)

    def test_later_inter_probe_gap_still_rejected(self):
        flow = self.flow(self.client(), interval=1, max_gap=5)
        flow.observation_clock = iter([100, 100.1, 106, 106.1]).__next__
        flow.probe('first-real', 'reply', 'A')
        with self.assertRaisesRegex(RuntimeError, 'gap'): flow.probe('later', 'reply', 'A')
        result = flow.finish()
        self.assertEqual(result['result'], 'FAIL'); self.assertEqual(len(result['records']), 2)


class StateSnapshotTests(unittest.TestCase):
    def inventory(self, now=100, age=10, direction='in'):
        wire = {'family': 4, 'rdomain': 0, 'addresses': ['10.0.0.2', '10.96.0.20'], 'ports': [41000, 5353]}
        stack = {'family': 4, 'rdomain': 0, 'addresses': ['10.0.0.2', '10.0.0.3'], 'ports': [41000, 5353]}
        if direction == 'out':
            wire, stack = stack, wire
            for k in (wire, stack):
                k['addresses'].reverse(); k['ports'].reverse()
        state = {'id': '0000000000000011', 'creator_id': '00000022', 'protocol': 17,
                 'direction': direction, 'wire': wire, 'stack': stack,
                 'age_seconds': age, 'expires_in_seconds': 30, 'timeout_class': 4}
        return {'schema_version': 1, 'collector': '5bsd-pf-state-inventory-v1', 'complete': True,
                'clock': 'guest-monotonic', 'collection_started': {'seconds': now, 'nanoseconds': 0},
                'collection_finished': {'seconds': now, 'nanoseconds': 1000000}, 'states': [state]}

    def correlate(self, data):
        return m.correlate_states(data, ['10.0.0.2', 41000], ['10.96.0.20', 5353], ['10.0.0.3', 5353])

    def test_proxy9_empty_requires_same_typed_state_both_frontends(self):
        for frontend,port in [('10.96.0.20',5353),('172.30.55.2',32053)]:
            for change in ('same','absent','wrong-backend','new-id'):
                with self.subTest(frontend=frontend,change=change), tempfile.TemporaryDirectory() as tmp:
                    a=args(Path(tmp));a.state_collector='/tmp/5bsd-pf-state-owned/collector';a.state_collector_sha256='a'*64
                    lab=m.Lab(a,fixture());lab.destination=frontend;lab.udp_port=port
                    lab.pods={'client':{'status':{'podIP':'10.0.0.2'}},'backend_a':{'status':{'podIP':'10.0.0.3'}}}
                    before=self.inventory();after=self.inventory(now=105,age=15)
                    for data in (before,after):
                        data['states'][0]['wire']['addresses'][1]=frontend;data['states'][0]['wire']['ports'][1]=port
                    if change=='absent':after['states']=[]
                    elif change=='wrong-backend':after['states'][0]['stack']['addresses'][1]='10.0.0.4'
                    elif change=='new-id':after['states'][0]['id']='0000000000000012'
                    lab.command=MagicMock(side_effect=['a'*64,json.dumps(before),'a'*64,json.dumps(after)])
                    baseline=lab.state_snapshot('before-empty')
                    if change=='same':
                        snapshot=lab.retained_snapshot('empty-converged',baseline)
                        self.assertTrue(snapshot['expected_retained_state'])
                        self.assertNotEqual(lab.report['retained_state_result'],'FAIL')
                    else:
                        with self.assertRaisesRegex(RuntimeError,'identity lost'):lab.retained_snapshot('empty-converged',baseline)

    def test_in_out_keys_and_expiry_preserved(self):
        for direction in ('in', 'out'):
            data = self.inventory(direction=direction); result = self.correlate(data)
            self.assertEqual(result['classification'], 'matched')
            self.assertEqual(result['matches'][0]['state']['wire'], data['states'][0]['wire'])
            self.assertEqual(result['matches'][0]['expiry_interval_guest_monotonic'], [129, 131.001])
            self.assertFalse(result['state_invalidation_verified'])

    def test_retained_identity_old_backend_after_convergence_fails(self):
        before = self.correlate(self.inventory())
        after = self.correlate(self.inventory(now=105, age=15))
        self.assertTrue(m.retained_former_state(before, after))
        for change in ('creator_id', 'id'):
            data = self.inventory(now=105, age=15); data['states'][0][change] = '0' * (7 if change == 'creator_id' else 15) + '3'
            self.assertFalse(m.retained_former_state(before, self.correlate(data)))

    def test_age_reuse_clock_reset_or_expired_not_retained_proof(self):
        before = self.correlate(self.inventory())
        for data in (self.inventory(now=105, age=1), self.inventory(now=2, age=1)):
            self.assertFalse(m.retained_former_state(before, self.correlate(data)))
        data = self.inventory(now=105, age=15); data['states'][0]['expires_in_seconds'] = 0
        self.assertFalse(m.retained_former_state(before, self.correlate(data)))

    def test_absence_tcp_direct_backend_and_other_source_never_prove_success(self):
        before = self.correlate(self.inventory())
        for kind in ('absent', 'tcp', 'direct', 'source'):
            data = self.inventory()
            if kind == 'absent': data['states'] = []
            elif kind == 'tcp': data['states'][0]['protocol'] = 6
            elif kind == 'direct': data['states'][0]['wire']['addresses'][1] = '10.0.0.3'
            else: data['states'][0]['wire']['ports'][0] = 41001
            result = self.correlate(data)
            self.assertEqual(result['classification'], 'absent')
            self.assertFalse(m.retained_former_state(before, result))
            self.assertFalse(result['state_invalidation_verified'])

    def test_multi_stage_and_routing_domain_are_ambiguous(self):
        data = self.inventory(); other = copy.deepcopy(data['states'][0]); other['id'] = '0000000000000022'; data['states'].append(other)
        self.assertEqual(self.correlate(data)['classification'], 'ambiguous')
        data = self.inventory(); data['states'][0]['wire']['rdomain'] = 1
        self.assertEqual(self.correlate(data)['classification'], 'ambiguous')

    def test_invalid_lifetime_duplicate_id_and_incomplete_rejected(self):
        for kind in ('time', 'id', 'complete'):
            data = self.inventory()
            if kind == 'time': data['states'][0]['age_seconds'] = -1
            elif kind == 'id': data['states'].append(copy.deepcopy(data['states'][0]))
            else: data['complete'] = False
            with self.assertRaises(RuntimeError): self.correlate(data)

    def test_retained_state_failure_does_not_relabel_observed_traffic(self):
        with tempfile.TemporaryDirectory() as temp:
            lab = SequenceLab(args(Path(temp)))
            def snapshot(label, baseline=None):
                if label == 'empty-converged': lab.report['retained_state_result'] = 'FAIL'
            lab.state_snapshot = snapshot
            report = lab.run()
            self.assertEqual(report['result'], 'FAIL')
            self.assertEqual(report['traffic_result'], 'PASS')
            self.assertFalse(report['state_invalidation_verified'])

    def test_snapshots_bracket_endpoint_mutation_and_convergence(self):
        with tempfile.TemporaryDirectory() as temp:
            lab = SequenceLab(args(Path(temp)))
            lab.state_snapshot = lambda label, baseline=None: lab.trace.append(('snapshot', label))
            self.assertEqual(lab.run()['result'], 'PASS')
            events = [x for x in lab.trace if x[0] in ('snapshot', 'endpoint', 'converge')]
            self.assertEqual(events, [('converge', 'backend_a'), ('snapshot', 'A-established'),
                ('snapshot', 'before-empty'), ('endpoint', None), ('converge', None),
                ('snapshot', 'empty-converged'), ('snapshot', 'before-B'),
                ('endpoint', 'backend_b'), ('converge', 'backend_b'),
                ('snapshot', 'B-converged'), ('snapshot', 'B-after')])

    def test_collector_hash_failure_prevents_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            a = args(Path(temp)); a.state_collector = '/tmp/5bsd-pf-state-owned/collector'; a.state_collector_sha256 = 'a'*64
            lab = m.Lab(a, fixture()); lab.command = MagicMock(return_value='b'*64)
            with self.assertRaisesRegex(RuntimeError, 'hash mismatch'): lab.state_snapshot('A')
            self.assertEqual(lab.command.call_count, 1)

    def test_snapshot_invokes_only_explicit_collector_and_preserves_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            a = args(Path(temp)); a.state_collector = '/tmp/5bsd-pf-state-owned/collector'; a.state_collector_sha256 = 'a'*64
            lab = m.Lab(a, fixture()); lab.destination = '10.96.0.20'
            lab.pods = {'client': {'status': {'podIP': '10.0.0.2'}}, 'backend_a': {'status': {'podIP': '10.0.0.3'}}}
            lab.command = MagicMock(side_effect=['a'*64, json.dumps(self.inventory()), 'a'*64, json.dumps(self.inventory(now=105, age=15))])
            baseline = lab.state_snapshot('before-empty')
            after = lab.state_snapshot('empty-converged', baseline)
            self.assertTrue(after['retained_former_state_after_convergence'])
            self.assertEqual(lab.report['retained_state_result'], 'FAIL')
            self.assertFalse(lab.report['state_invalidation_verified'])
            self.assertEqual(lab.command.call_args_list[1].args, ('worker', [a.state_collector]))


class ClientDiagnosticsTests(unittest.TestCase):
    def run_client(self, program, records=None):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        work = Path(temp.name); lab = m.Lab(args(work), fixture())
        lab.pods = {'client': {'status': {'podIP': '10.0.0.2'}}}
        lab.ssh = lambda *a: [sys.executable, '-c', program]
        client = m.Client(lab, '10.96.0.20', 5353, 41000)
        client.records = records or []
        return client, work

    def test_non_json_stderr_does_not_corrupt_valid_stdout_summary(self):
        client, work = self.run_client("import sys; sys.stdin.read(); sys.stderr.write('Websocket diagnostic\\n'); print('{\"event\":\"summary\",\"probes\":0,\"failures\":0,\"result\":\"PASS\"}')")
        client.close()
        self.assertIn('Websocket diagnostic', (work/'client-stderr-41000.txt').read_text())
        self.assertNotIn('Websocket', (work/'client-close-41000.txt').read_text())
        self.assertTrue(json.loads((work/'client-stderr-41000-metadata.txt').read_text())['drained_to_eof'])

    def test_missing_summary_still_fails_with_stderr_saved(self):
        client, work = self.run_client("import sys; sys.stdin.read(); sys.stderr.write('Websocket Ping timeout\\n')")
        with self.assertRaisesRegex(RuntimeError, 'summary absent'): client.close()
        self.assertIn('Ping timeout', (work/'client-stderr-41000.txt').read_text())

    def test_nonzero_transport_exit_with_success_summary_fails(self):
        for code in (1, 255):
            # kubectl may write WebSocket/SSH transport diagnostics after the
            # remote process has already emitted its valid stdout summary.
            # Keep the historical failure mode recognizable: diagnostics must
            # not be fed to the JSON summary parser, but a broken transport
            # still cannot turn the run into a pass.
            client, work = self.run_client("import sys; sys.stdin.read(); sys.stderr.write('error reading from error stream: transport timeout\\n'); print('{\"event\":\"summary\",\"probes\":0,\"failures\":0,\"result\":\"PASS\"}'); sys.exit(" + str(code) + ")")
            with self.assertRaisesRegex(RuntimeError, 'transport/exit'): client.close()
            self.assertIn('transport timeout', (work/'client-stderr-41000.txt').read_text())
            self.assertIn('"event":"summary"', (work/'client-close-41000.txt').read_text())

    def test_valid_failed_probe_summary_requires_matching_exit(self):
        program = "import sys; sys.stdin.read(); print('{\"event\":\"summary\",\"probes\":1,\"failures\":1,\"result\":\"FAIL\"}'); sys.exit(1)"
        client, work = self.run_client(program, [{'result': 'FAIL'}]); client.close()
        self.assertIn('FAIL', (work/'client-close-41000.txt').read_text())

    def test_stderr_flood_is_drained_bounded_and_fails(self):
        client, work = self.run_client("import sys; sys.stderr.write('x' * (2*1024*1024)); sys.stdin.read(); print('{\"event\":\"summary\",\"probes\":0,\"failures\":0,\"result\":\"PASS\"}')")
        with self.assertRaisesRegex(RuntimeError, 'stderr capture'): client.close()
        metadata = json.loads((work/'client-stderr-41000-metadata.txt').read_text())
        self.assertEqual(metadata['received_bytes'], 2*1024*1024)
        self.assertEqual(metadata['retained_bytes'], 1024*1024)
        self.assertTrue(metadata['drained_to_eof']); self.assertTrue(metadata['truncated'])
        self.assertLess((work/'client-stderr-41000.txt').stat().st_size, 1024*1024 + 1000)

if __name__ == '__main__': unittest.main()
