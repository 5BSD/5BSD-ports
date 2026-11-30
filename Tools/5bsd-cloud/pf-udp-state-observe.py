#!/usr/bin/env python3.12
"""Classify saved PF state inventory; never opens /dev/pf or changes any state."""
import argparse
from collections import Counter, defaultdict
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import sys

MAX_BYTES = 64 * 1024 * 1024
MAX_STATES = 65536


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{label}: integer in {low}..{high} required')
    return value


def address(value, family):
    if not isinstance(value, str) or "%" in value:
        raise ValueError("unscoped text IP address required")
    ip = ipaddress.ip_address(value)
    if ip.version != family:
        raise ValueError('address family mismatch')
    return str(ip)


def text(value, label):
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ValueError(f'{label}: nonempty bounded string required')
    return value


def endpoint(value, family):
    return (address(value['address'], family), integer(value['port'], 1, 65535, 'endpoint port'))


def key(value):
    family = integer(value['family'], 4, 6, 'family')
    if family not in (4, 6):
        raise ValueError('unsupported address family')
    rdomain = integer(value['rdomain'], 0, 65535, 'rdomain')
    if len(value['addresses']) != 2 or len(value['ports']) != 2:
        raise ValueError('two key addresses and ports required')
    return {'family': family, 'rdomain': rdomain,
            'addresses': [address(a, family) for a in value['addresses']],
            'ports': [integer(p, 0, 65535, 'state port') for p in value['ports']]}


def ownership_index(document):
    if type(document.get('schema_version')) is not int or document['schema_version'] != 1:
        raise ValueError('unsupported ownership schema')
    records = document['frontends']
    if not isinstance(records, list) or not records or len(records) > 4096:
        raise ValueError('1..4096 explicit frontend policy records required')
    frontends, backends = defaultdict(list), set()
    identities = set()
    for record in records:
        uid = text(record['service_uid'], 'service UID')
        generation = text(record['effective_generation'], 'effective generation')
        policy = text(record['source_class'], 'source class')
        if record.get('protocol') != 'udp' or record.get('kind') not in ('ClusterIP', 'NodePort'):
            raise ValueError('explicit UDP ClusterIP/NodePort required')
        family = integer(record['family'], 4, 6, 'frontend family')
        if family not in (4, 6):
            raise ValueError('unsupported frontend family')
        frontend = endpoint(record, family)
        rdomain = integer(record['rdomain'], 0, 65535, 'frontend rdomain')
        identity = (uid, family, *frontend, rdomain, policy)
        if identity in identities:
            raise ValueError('duplicate ownership policy identity')
        identities.add(identity)
        include, exclude = [], []
        for field, output in [('source_cidrs', include), ('exclude_source_cidrs', exclude)]:
            if not isinstance(record[field], list) or len(record[field]) > 4096:
                raise ValueError('bounded explicit source CIDR lists required')
            for cidr in record[field]:
                if not isinstance(cidr, str):
                    raise ValueError("text source CIDR required")
                network = ipaddress.ip_network(cidr, strict=True)
                if network.version != family:
                    raise ValueError('source CIDR family mismatch')
                output.append(network)
        if not include:
            raise ValueError('explicit source scope required')
        pools = {}
        for field in ('former_endpoints', 'current_endpoints'):
            if not isinstance(record[field], list) or len(record[field]) > MAX_STATES:
                raise ValueError('bounded endpoint lists required')
            pools[field] = {endpoint(e, family) for e in record[field]}
        entry = dict(uid=uid, generation=generation, policy=policy, include=include, exclude=exclude, **pools)
        frontends[(family, *frontend, rdomain)].append(entry)
        backends.update((family, *e, rdomain) for e in pools['former_endpoints'] | pools['current_endpoints'])
    return frontends, backends


def classify(inventory, ownership):
    if type(inventory.get('schema_version')) is not int or inventory['schema_version'] != 1 or inventory.get('collector') != '5bsd-pf-state-inventory-v1':
        raise ValueError('unsupported inventory schema/collector')
    if inventory.get('complete') is not True:
        raise ValueError('incomplete inventory cannot be classified')
    states = inventory['states']
    if not isinstance(states, list) or len(states) > MAX_STATES:
        raise ValueError('bounded state list required')
    frontends, backends = ownership_index(ownership)
    identities, results = set(), []
    for state in states:
        sid, creator = state['id'], state['creator_id']
        if not isinstance(sid, str) or not re.fullmatch(r'[0-9a-f]{16}', sid) or int(sid, 16) == 0:
            raise ValueError('nonzero canonical state ID required')
        if not isinstance(creator, str) or not re.fullmatch(r'[0-9a-f]{8}', creator) or int(creator, 16) == 0:
            raise ValueError('nonzero canonical creator ID required')
        if (sid, creator) in identities:
            raise ValueError('duplicate state identity')
        identities.add((sid, creator))
        protocol = integer(state['protocol'], 0, 255, 'protocol')
        result = {'id': sid, 'creator_id': creator, 'protocol': protocol,
                  'ownership_verified': False, 'authorizes_deletion': False}
        results.append(result)
        if protocol != 17:
            result.update(classification='excluded', reason='not_udp')
            continue
        try:
            wire, stack = key(state['wire']), key(state['stack'])
        except (ValueError, TypeError, KeyError) as error:
            result.update(classification='ambiguous', reason='unsupported_or_invalid_keys', detail=str(error))
            continue
        direction = state['direction']
        if direction not in ('in', 'out'):
            result.update(classification='ambiguous', reason='unsupported_direction')
            continue
        if wire['family'] != stack['family'] or wire['rdomain'] != stack['rdomain']:
            result.update(classification='ambiguous', reason='family_or_routing_domain_translation')
            continue
        if wire['family'] == 6 and any(ipaddress.ip_address(a).is_link_local for k in (wire, stack) for a in k['addresses']):
            result.update(classification='ambiguous', reason='link_local_interface_scope_unresolved')
            continue
        original, translated, source, destination = (wire, stack, 0, 1) if direction == 'in' else (stack, wire, 1, 0)
        frontend = (original['family'], original['addresses'][destination], original['ports'][destination], original['rdomain'])
        backend = (translated['addresses'][destination], translated['ports'][destination])
        result.update(original_source={'address': original['addresses'][source], 'port': original['ports'][source]},
                      original_destination={'address': frontend[1], 'port': frontend[2]},
                      translated_destination={'address': backend[0], 'port': backend[1]},
                      family=frontend[0], rdomain=frontend[3], direction=direction)
        owners = frontends.get(frontend, [])
        if not owners:
            backend_key = (translated['family'], *backend, translated['rdomain'])
            if backend_key in backends:
                result.update(classification='unattributable', reason='backend_flow_without_service_frontend')
            else:
                result.update(classification='excluded', reason='outside_explicit_frontend_scope')
            continue
        if len({o['uid'] for o in owners}) != 1 or len({o['generation'] for o in owners}) != 1:
            result.update(classification='ambiguous', reason='conflicting_frontend_ownership')
            continue
        client = ipaddress.ip_address(original['addresses'][source])
        selected = [o for o in owners if any(client in n for n in o['include']) and not any(client in n for n in o['exclude'])]
        if len(selected) != 1:
            result.update(classification='ambiguous', reason='source_scope_missing_or_overlapping', matching_classes=len(selected))
            continue
        owner = selected[0]
        result.update(asserted_service_uid=owner['uid'], asserted_generation=owner['generation'], source_class=owner['policy'])
        if backend in owner['current_endpoints']:
            result.update(classification='excluded', reason='endpoint_still_eligible')
        elif backend not in owner['former_endpoints']:
            result.update(classification='unattributable', reason='endpoint_not_in_asserted_history')
        elif backend == (frontend[1], frontend[2]):
            result.update(classification='ambiguous', reason='no_destination_translation')
        else:
            result.update(classification='retained_mapping_candidate', reason='former_endpoint_no_longer_eligible')
    return {'schema_version': 1, 'result': 'OBSERVATION_ONLY', 'authorizes_deletion': False,
            'states_observed': len(states), 'counts': dict(Counter(r['classification'] for r in results)),
            'limitations': ['Ownership assertions are operator input, not kernel-verified provenance.',
                            'Snapshot and rule generation are not an atomic transaction.',
                            'No state mutation, compare-and-delete, restart reconciliation or multistage attribution is implemented.'],
            'observations': results}


def load(path):
    with path.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('input exceeds 64 MiB')
    def unique(pairs):
        value = {}
        for k, v in pairs:
            if k in value:
                raise ValueError('duplicate JSON object key')
            value[k] = v
        return value
    return json.loads(raw, object_pairs_hook=unique), hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', type=Path, required=True)
    parser.add_argument('--ownership', type=Path, required=True)
    args = parser.parse_args()
    try:
        inventory, inventory_hash = load(args.inventory)
        ownership, ownership_hash = load(args.ownership)
        report = classify(inventory, ownership)
        report.update(inventory_sha256=inventory_hash, ownership_sha256=ownership_hash)
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
        print(json.dumps({'result': 'INVALID_INPUT', 'error': str(error), 'authorizes_deletion': False}))
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
