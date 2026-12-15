#!/usr/bin/env python3
"""Compare text-file SPDX identifier markers with a recorded inventory.

This is a marker screen, not a license classifier or a complete audit.
"""
import argparse
import hashlib
from pathlib import Path
import re
import sys

MARKER = re.compile(r'^\s*(?:(?://|/\*|\*|#|;|--)\s*)?SPDX-License-Identifier:\s*(.*?)\s*(?:\*/)?\s*$')
HEADER = '# Pico SDK 2.3.1 text-file SPDX marker screen; shebang-normalized SHA256, expression, path\n'


def inventory(root):
    rows = []
    for path in sorted(root.rglob('*')):
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        if b'SPDX-License-Identifier:' not in data or b'\0' in data:
            continue
        expressions = set()
        for line in data.decode('utf-8', errors='replace').splitlines():
            match = MARKER.match(line)
            if match and match.group(1):
                expressions.add(match.group(1).strip())
        for expression in sorted(expressions):
            relative = path.relative_to(root).as_posix()
            if any(c in relative or c in expression for c in '\t\r\n'):
                raise ValueError('tab or newline in path or SPDX marker')
            normalized = data
            if data.startswith(b"#!"):
                first_newline = data.find(b"\n")
                normalized = b"#!<interpreter>\n" + (data[first_newline + 1:] if first_newline >= 0 else b"")
            rows.append(f'{hashlib.sha256(normalized).hexdigest()}\t{expression}\t{relative}\n')
    return HEADER + ''.join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error('SDK root is not a directory')
    actual = inventory(args.root)
    if args.write:
        args.manifest.write_text(actual, encoding='utf-8')
    elif actual != args.manifest.read_text(encoding='utf-8'):
        print('SPDX marker inventory differs from staged SDK', file=sys.stderr)
        return 1
    print(f'SPDX marker inventory: {actual.count(chr(10)) - 1} entries')
    return 0


if __name__ == '__main__':
    sys.exit(main())
