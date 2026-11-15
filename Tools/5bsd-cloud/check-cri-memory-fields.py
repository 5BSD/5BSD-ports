#!/usr/bin/env python3.12
"""Validate captured CRI memory fields for explicitly identified running probe pods."""
import argparse
import hashlib
import json
from pathlib import Path


def uint64(value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError('measurement must be an unsigned integer')
    if isinstance(value, str) and (not value.isascii() or not value.isdigit()):
        raise ValueError('measurement must be an unsigned decimal integer')
    number = int(value)
    if not 0 <= number <= 2**64 - 1:
        raise ValueError('measurement is outside uint64 range')
    return number


def validate(containers, sandboxes, expected):
    if not expected or len(set(expected.values())) != len(expected):
        raise ValueError('nonempty distinct expected pod UIDs required')
    by_uid = {}
    container_ids = set()
    checked = []

    def memory(value):
        if uint64(value.get('timestamp', 0)) <= 0:
            raise ValueError('missing memory observation timestamp')
        resident = []
        for field in ('usageBytes', 'rssBytes', 'workingSetBytes'):
            raw = value.get(field)
            if not isinstance(raw, dict) or 'value' not in raw:
                raise ValueError('missing measured '+field)
            resident.append(uint64(raw['value']))
        if min(resident) <= 0 or len(set(resident)) != 1:
            raise ValueError('probe resident fields must be positive and consistent')
        for field in ('availableBytes', 'pageFaults', 'majorPageFaults'):
            if value.get(field) is not None:
                raise ValueError('unsupported field presented as measured: '+field)

    for row in containers.get('stats', []):
        attrs = row['attributes']
        uid = attrs.get('labels', {}).get('io.kubernetes.pod.uid')
        if uid not in expected.values():
            continue
        identity = attrs['id']
        if not identity or identity in container_ids:
            raise ValueError('missing/duplicate container identity')
        container_ids.add(identity)
        memory(row.get('memory', {}))
        by_uid.setdefault(uid, set()).add(identity)

    seen = set()
    for row in sandboxes.get('stats', []):
        meta = row['attributes']['metadata']
        uid = meta['uid']
        if uid not in expected.values():
            continue
        if expected.get(meta['name']) != uid or uid in seen:
            raise ValueError('pod identity mismatch or duplicate sandbox')
        seen.add(uid)
        data = row.get('linux') or {}
        memory(data.get('memory', {}))
        members = data.get('containers', [])
        ids = [c['attributes']['id'] for c in members]
        if not ids or len(set(ids)) != len(ids) or set(ids) != by_uid.get(uid):
            raise ValueError('sandbox/container observations do not identify the same containers')
        for member in members:
            memory(member.get('memory', {}))
        checked.append({'pod': meta['name'], 'uid': uid, 'containers': sorted(ids)})
    if seen != set(expected.values()):
        raise ValueError('expected pod statistics missing')
    return checked


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('container-stats', 'pod-stats', 'expected-pods', 'output'):
        p.add_argument('--'+name, type=Path, required=True)
    a = p.parse_args()
    if a.output.exists():
        p.error('new output required')
    inputs = [a.container_stats, a.pod_stats, a.expected_pods]
    report = {'scope': 'Captured probe identity and resident-memory field semantics only; not measurement accuracy, enforced limits, eviction or conformance',
              'inputs': {str(x): hashlib.sha256(x.read_bytes()).hexdigest() for x in inputs}}
    try:
        report['pods'] = validate(*(json.loads(x.read_text()) for x in inputs))
        report['result'] = 'PASS'
    except (ValueError, KeyError, TypeError) as error:
        report.update(result='FAIL', error=str(error))
    a.output.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report))
    return report['result'] != 'PASS'


if __name__ == '__main__':
    raise SystemExit(main())
