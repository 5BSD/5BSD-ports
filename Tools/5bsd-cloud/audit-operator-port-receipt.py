#!/usr/bin/env python3.12
"""Compare a retained operator-tool receipt with the exact current port inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def port_inputs(port):
    paths = [p for p in port.iterdir() if p.is_file()]
    paths += [p for p in (port/'files').rglob('*') if p.is_file()]
    return {str(p.relative_to(port)): sha(p) for p in sorted(paths)}


def current_version(port):
    makefile = (port/'Makefile').read_text()
    def value(name, required=True):
        found = re.findall(r'^'+name+r'=\s*([^\s#]+)\s*$', makefile, re.MULTILINE)
        if len(found) > 1 or (required and len(found) != 1):
            raise ValueError('expected one literal '+name+' in '+str(port/'Makefile'))
        return found[0] if found else ''
    version = value('PORTVERSION', False) or value('DISTVERSION')
    revision = value('PORTREVISION', False) or '0'
    return version, int(revision)


def audit(port, receipt_path):
    port = Path(port)
    receipt_path = Path(receipt_path)
    receipt = json.loads(receipt_path.read_text())
    expected = receipt.get('port_inputs')
    source_head = None
    if isinstance(expected, dict):
        actual = port_inputs(port)
        scope = 'full_port_inventory'
    else:
        # Older queued package receipts kept exact command-input hashes in
        # the sibling request.json instead of embedding a full port inventory.
        # Compare only those declared inputs and report that narrower scope.
        request_path = receipt_path.with_name('request.json')
        if not request_path.is_file():
            raise ValueError('receipt lacks port_inputs and sibling request.json')
        request = json.loads(request_path.read_text())
        command = request.get('command', [])
        if not any(str(command[index + 1]) == str(port) for index, item in enumerate(command[:-1])
                   if item == '-C'):
            raise ValueError('legacy request does not build the requested port')
        all_inputs = request.get('inputs_sha256', {})
        expected = {name: digest for name, digest in all_inputs.items()
                    if port in Path(name).parents}
        if not expected:
            raise ValueError('legacy request has no hashed inputs for requested port')
        actual = {name: sha(Path(name)) for name in expected if Path(name).is_file()}
        source_head = request.get('source_state', {}).get('head')
        scope = 'declared_build_inputs'
    version, revision = current_version(port)
    if scope == 'full_port_inventory':
        differences = sorted(set(expected) ^ set(actual) |
                             {name for name in set(expected) & set(actual) if expected[name] != actual[name]})
    else:
        differences = sorted(name for name in expected if expected[name] != actual.get(name))
    return {
        'port': str(port), 'current_version': version, 'current_portrevision': revision,
        'receipt': str(receipt_path), 'receipt_result': receipt.get('result'),
        'inventory_scope': scope, 'source_head_at_build': source_head,
        'receipt_package': receipt.get('package_path'), 'receipt_binary_sha256': receipt.get('binary_sha256'),
        # A partial legacy input list cannot establish a complete source match.
        'source_matches': (not differences) if scope == 'full_port_inventory' else None,
        'declared_inputs_match': not differences, 'differing_inputs': differences,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=Path, required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = audit(args.port, args.receipt)
    except (OSError, ValueError, json.JSONDecodeError, IndexError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    if result['source_matches'] is None:
        return 2 if result['declared_inputs_match'] else 1
    return 0 if result['source_matches'] else 1


if __name__ == '__main__':
    sys.exit(main())
