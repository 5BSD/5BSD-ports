#!/usr/bin/env python3.12
"""Compare NodeInfo with separately collected kernel/OS metadata snapshots.

This validates supplied evidence only, not SSH identity, readiness or workloads.
"""
import re


def validate(node, kernel):
    meta = node['metadata']
    info = node['status']['nodeInfo']
    if not meta.get('uid') or meta['name'] != kernel['node_name']:
        raise ValueError('node identity does not match the kernel snapshot')
    if info.get('operatingSystem') != 'freebsd' or meta['labels'].get('kubernetes.io/os') != 'freebsd':
        raise ValueError('node must report its actual FreeBSD platform')
    raw = kernel['boot_id_hex']
    if not isinstance(raw, str) or not re.fullmatch('[0-9a-f]{32}', raw):
        raise ValueError('expected exactly 16 kernel boot-ID bytes')
    expected_id = '-'.join((raw[:8], raw[8:12], raw[12:16], raw[16:20], raw[20:]))
    expected = {'bootID': expected_id, 'kernelVersion': kernel['kernel_version'], 'osImage': kernel['os_image']}
    for key, value in expected.items():
        if not isinstance(value, str) or not value.strip() or info.get(key) != value:
            raise ValueError('node metadata mismatch: '+key)
    return {'node_name': meta['name'], 'node_uid': meta['uid'], **expected}


def validate_transition(before_node, before_kernel, after_node, after_kernel, transition):
    before = validate(before_node, before_kernel)
    after = validate(after_node, after_kernel)
    if transition not in ('kubelet-restart', 'guest-reboot'):
        raise ValueError('unknown lifecycle transition')
    if any(before[key] != after[key] for key in ('node_name', 'node_uid')):
        raise ValueError('node was replaced during lifecycle check')
    changed = before['bootID'] != after['bootID']
    if changed != (transition == 'guest-reboot'):
        raise ValueError('boot ID does not reflect the observed lifecycle transition')
    return {'before': before, 'after': after, 'transition': transition}


def main(argv=None):
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node-snapshot', type=Path, required=True)
    parser.add_argument('--kernel-snapshot', type=Path, required=True)
    parser.add_argument('--previous-node-snapshot', type=Path)
    parser.add_argument('--previous-kernel-snapshot', type=Path)
    parser.add_argument('--transition', choices=('kubelet-restart', 'guest-reboot'))
    args = parser.parse_args(argv)
    previous = (args.previous_node_snapshot, args.previous_kernel_snapshot, args.transition)
    if any(previous) and not all(previous):
        parser.error('a transition requires both previous snapshots')
    result = {'scope': 'Supplied NodeInfo/kernel metadata snapshots only; not guest identity, readiness or workload acceptance'}
    try:
        node = json.loads(args.node_snapshot.read_text())
        kernel = json.loads(args.kernel_snapshot.read_text())
        if args.transition:
            result['metadata'] = validate_transition(
                json.loads(args.previous_node_snapshot.read_text()),
                json.loads(args.previous_kernel_snapshot.read_text()),
                node, kernel, args.transition)
            result['result'] = 'PASS_METADATA_TRANSITION_ONLY'
        else:
            result['metadata'] = validate(node, kernel)
            result['result'] = 'PASS_METADATA_ONLY'
    except (OSError, ValueError, KeyError, TypeError) as error:
        result.update(result='FAIL', error=str(error))
    print(json.dumps(result, indent=2))
    return result['result'] == 'FAIL'


if __name__ == '__main__':
    raise SystemExit(main())
