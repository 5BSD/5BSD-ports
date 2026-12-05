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
    actual = port_inputs(port)
    version, revision = current_version(port)
    if not isinstance(expected, dict):
        raise ValueError('receipt lacks port_inputs source inventory')
    differences = sorted(set(expected) ^ set(actual) |
                         {name for name in set(expected) & set(actual) if expected[name] != actual[name]})
    return {
        'port': str(port), 'current_version': version, 'current_portrevision': revision,
        'receipt': str(receipt_path), 'receipt_result': receipt.get('result'),
        'receipt_package': receipt.get('package_path'), 'receipt_binary_sha256': receipt.get('binary_sha256'),
        'source_matches': not differences, 'differing_inputs': differences,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=Path, required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = audit(args.port, args.receipt)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result['source_matches'] else 1


if __name__ == '__main__':
    sys.exit(main())
