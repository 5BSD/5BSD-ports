#!/usr/bin/env python3.12
"""Offline state classification tests; no PF device, socket, guest or compiler."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('observe', Path(__file__).with_name('pf-udp-state-observe.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def ep(address='10.244.1.9', port=5353):
    return {'address': address, 'port': port}


def owner():
    return {'schema_version': 1, 'frontends': [{
        'service_uid': 'uid-1', 'effective_generation': 'generation-2', 'source_class': 'all',
        'protocol': 'udp', 'kind': 'ClusterIP', 'family': 4, 'address': '10.96.0.20', 'port': 53,
        'rdomain': 0, 'source_cidrs': ['0.0.0.0/0'], 'exclude_source_cidrs': [],
        'former_endpoints': [ep()], 'current_endpoints': [ep('10.244.1.10')]}]}


def state(direction='in'):
    source, frontend, backend = '10.244.1.5', '10.96.0.20', '10.244.1.9'
    original = {'family': 4, 'rdomain': 0, 'addresses': [source, frontend], 'ports': [41001, 53]}
    translated = {'family': 4, 'rdomain': 0, 'addresses': [source, backend], 'ports': [41001, 5353]}
    if direction == 'out':
        for key in (original, translated):
            key['addresses'].reverse()
            key['ports'].reverse()
    return {'id': '0000000000000001', 'creator_id': '00000002', 'protocol': 17,
            'direction': direction, 'wire': original if direction == 'in' else translated,
            'stack': translated if direction == 'in' else original}


def inventory(*states):
    return {'schema_version': 1, 'collector': '5bsd-pf-state-inventory-v1', 'complete': True, 'states': list(states)}


class StateTests(unittest.TestCase):
    def observe(self, s=None, o=None):
        result = m.classify(inventory(s if s is not None else state()), o if o is not None else owner())
        self.assertFalse(result['authorizes_deletion'])
        self.assertEqual(result['result'], 'OBSERVATION_ONLY')
        observation = result['observations'][0]
        self.assertFalse(observation['ownership_verified'])
        self.assertFalse(observation['authorizes_deletion'])
        return observation

    def test_inbound_former_endpoint(self):
        r = self.observe()
        self.assertEqual(r['classification'], 'retained_mapping_candidate')
        self.assertEqual(r['original_destination'], ep('10.96.0.20', 53))
        self.assertEqual(r['translated_destination'], ep())

    def test_outbound_uses_original_source_despite_snat(self):
        s, o = state('out'), owner()
        s['wire']['addresses'][1] = '172.30.55.2'
        s['wire']['ports'][1] = 51000
        o['frontends'][0]['source_cidrs'] = ['10.244.1.0/24']
        r = self.observe(s, o)
        self.assertEqual(r['classification'], 'retained_mapping_candidate')
        self.assertEqual(r['original_source'], ep('10.244.1.5', 41001))

    def test_ipv6(self):
        s, o = state(), owner()
        for k in ('wire', 'stack'):
            s[k]['family'] = 6
            s[k]['addresses'][0] = 'fd01::5'
        s['wire']['addresses'][1], s['stack']['addresses'][1] = 'fd02::20', 'fd01::9'
        f = o['frontends'][0]
        f.update(family=6, address='fd02::20', source_cidrs=['::/0'], former_endpoints=[ep('fd01::9')], current_endpoints=[])
        self.assertEqual(self.observe(s, o)['classification'], 'retained_mapping_candidate')

    def test_ipv6_link_local_scope_is_not_guessed(self):
        s = state()
        for k in ('wire', 'stack'):
            s[k]['family'] = 6
            s[k]['addresses'] = ['fe80::5', 'fd01::9']
        self.assertEqual(self.observe(s)['reason'], 'link_local_interface_scope_unresolved')

    def test_unchanged_endpoint_excluded(self):
        o = owner(); o['frontends'][0]['current_endpoints'] = [ep()]
        self.assertEqual(self.observe(o=o)['reason'], 'endpoint_still_eligible')

    def test_changed_target_port_is_distinct(self):
        o = owner(); o['frontends'][0]['current_endpoints'] = [ep(port=5354)]
        self.assertEqual(self.observe(o=o)['classification'], 'retained_mapping_candidate')

    def test_tcp_same_tuple_excluded(self):
        s = state(); s['protocol'] = 6
        self.assertEqual(self.observe(s)['reason'], 'not_udp')

    def test_direct_backend_and_auxiliary_flow_unattributable(self):
        for snat in (False, True):
            s = state(); s['wire'] = copy.deepcopy(s['stack'])
            if snat: s['stack']['addresses'][0] = '172.30.55.2'
            r = self.observe(s)
            self.assertEqual(r['classification'], 'unattributable')
            self.assertEqual(r['reason'], 'backend_flow_without_service_frontend')

    def test_other_port_does_not_gain_frontend_ownership(self):
        s = state(); s['wire']['ports'][1] = 54
        self.assertEqual(self.observe(s)['classification'], 'unattributable')

    def test_routing_domain_is_part_of_identity(self):
        s = state()
        for k in ('wire', 'stack'): s[k]['rdomain'] = 5
        self.assertEqual(self.observe(s)['reason'], 'outside_explicit_frontend_scope')

    def test_translation_between_routing_domains_is_ambiguous(self):
        s = state(); s['stack']['rdomain'] = 5
        self.assertEqual(self.observe(s)['reason'], 'family_or_routing_domain_translation')

    def test_af_translation_is_ambiguous(self):
        s = state(); s['stack'].update(family=6, addresses=['fd01::5', 'fd01::9'])
        self.assertEqual(self.observe(s)['reason'], 'family_or_routing_domain_translation')

    def test_overlapping_source_classes_are_ambiguous(self):
        o = owner(); other = copy.deepcopy(o['frontends'][0]); other['source_class'] = 'pods'
        other['source_cidrs'] = ['10.244.0.0/16']; o['frontends'].append(other)
        self.assertEqual(self.observe(o=o)['reason'], 'source_scope_missing_or_overlapping')

    def test_explicit_exclusions_make_source_classes_disjoint(self):
        o = owner(); other = copy.deepcopy(o['frontends'][0]); other['source_class'] = 'pods'
        other['source_cidrs'] = ['10.244.0.0/16']; o['frontends'].append(other)
        o['frontends'][0]['exclude_source_cidrs'] = ['10.244.0.0/16']
        self.assertEqual(self.observe(o=o)['source_class'], 'pods')

    def test_missing_source_scope_is_ambiguous(self):
        o = owner(); o['frontends'][0]['source_cidrs'] = ['192.0.2.0/24']
        self.assertEqual(self.observe(o=o)['reason'], 'source_scope_missing_or_overlapping')

    def test_conflicting_service_uid_or_generation_is_ambiguous(self):
        for field in ('service_uid', 'effective_generation'):
            o = owner(); other = copy.deepcopy(o['frontends'][0]); other[field] = 'other'
            other['source_class'] = 'other'; o['frontends'].append(other)
            self.assertEqual(self.observe(o=o)['reason'], 'conflicting_frontend_ownership')

    def test_unknown_backend_is_unattributable(self):
        s = state(); s['stack']['addresses'][1] = '10.244.1.99'
        self.assertEqual(self.observe(s)['reason'], 'endpoint_not_in_asserted_history')

    def test_no_translation_cannot_prove_retained_mapping(self):
        s, o = state(), owner(); s['stack'] = copy.deepcopy(s['wire'])
        o['frontends'][0]['former_endpoints'] = [ep('10.96.0.20', 53)]
        self.assertEqual(self.observe(s, o)['reason'], 'no_destination_translation')

    def test_invalid_udp_keys_remain_ambiguous(self):
        for bad in (None, [], {'family': 0}, {'family': 4, 'rdomain': 0, 'addresses': [], 'ports': []}):
            s = state(); s['wire'] = bad
            self.assertEqual(self.observe(s)['reason'], 'unsupported_or_invalid_keys')

    def test_duplicate_state_identity_rejected(self):
        with self.assertRaisesRegex(ValueError, 'duplicate state'):
            m.classify(inventory(state(), state()), owner())

    def test_incomplete_snapshot_rejected(self):
        i = inventory(state()); i['complete'] = False
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            m.classify(i, owner())

    def test_empty_inventory_reports_observation_not_qualification(self):
        result = m.classify(inventory(), owner())
        self.assertEqual(result['states_observed'], 0)
        self.assertEqual(result['result'], 'OBSERVATION_ONLY')
        self.assertFalse(result['authorizes_deletion'])

    def test_ownership_requires_explicit_scope_and_bounded_ports(self):
        for field, value in [('source_cidrs', []), ('port', True), ('family', 5), ('address', 123), ('protocol', 'tcp')]:
            o = owner(); o['frontends'][0][field] = value
            with self.assertRaises(ValueError): m.classify(inventory(state()), o)

    def test_cli_records_exact_input_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp); a = p/'inventory.json'; b = p/'ownership.json'
            a.write_text(json.dumps(inventory(state()))); b.write_text(json.dumps(owner()))
            output = io.StringIO()
            with patch.object(sys, 'argv', ['observe', '--inventory', str(a), '--ownership', str(b)]), contextlib.redirect_stdout(output):
                code = m.main()
            result = json.loads(output.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(result['inventory_sha256'], m.hashlib.sha256(a.read_bytes()).hexdigest())
            self.assertEqual(result['ownership_sha256'], m.hashlib.sha256(b.read_bytes()).hexdigest())

    def test_duplicate_json_key_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)/'bad.json'; p.write_text('{"complete":false,"complete":true}')
            with self.assertRaisesRegex(ValueError, 'duplicate JSON'): m.load(p)


if __name__ == '__main__':
    unittest.main()
