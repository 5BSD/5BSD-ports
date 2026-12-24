#!/usr/local/bin/python3.12
"""Check port account IDs and primary groups against 5BSD base accounts."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys

# Existing upstream exceptions, not introduced by the 2026-12 sync.
UID_ALIASES = {336: frozenset(('_pma', 'snac'))}
DUPLICATE_UID_NAMES = {'archiva': frozenset((232, 871))}
GROUP_MISMATCHES = {('archiva', '871', '232')}

def read(path):
    entries = []
    free = set()
    for line in path.read_text().splitlines():
        m = re.fullmatch(r'#\s*free:\s*(\d+)\s*', line)
        if m:
            free.add(int(m.group(1)))
        if not line or line.startswith('#'):
            continue
        fields = line.split(':')
        if len(fields) < 4 or not fields[2].isdigit():
            raise ValueError(f'{path}: malformed account entry: {line}')
        entries.append(fields)
    return entries, free

def check(ports, base):
    failures = []
    tables = {}
    for filename, basefile, aliases in [('UIDs', 'master.passwd', UID_ALIASES), ('GIDs', 'group', {})]:
        entries, free = read(ports / filename)
        base_entries, _ = read(base / basefile)
        tables[filename] = entries
        ids, names = defaultdict(set), defaultdict(set)
        for fields in entries:
            ids[int(fields[2])].add(fields[0])
            names[fields[0]].add(int(fields[2]))
        for name, values in names.items():
            if len(values) > 1 and frozenset(values) != (DUPLICATE_UID_NAMES.get(name) if filename == 'UIDs' else None):
                failures.append(f'{filename}: duplicate name {name}: {sorted(values)}')
        for number, users in ids.items():
            if len(users) > 1 and frozenset(users) != aliases.get(number):
                failures.append(f'{filename}: duplicate ID {number}: {sorted(users)}')
            if number in free:
                failures.append(f'{filename}: ID {number} is used but marked free')
        base_ids = defaultdict(set)
        for fields in base_entries: base_ids[int(fields[2])].add(fields[0])
        for number, users in ids.items():
            if number in base_ids and not users.issubset(base_ids[number]):
                failures.append(f'{filename}: ID {number} conflicts with base {sorted(base_ids[number])}: {sorted(users)}')
    groups = {g[0]: g[2] for g in tables['GIDs']}
    for user in tables['UIDs']:
        if user[0] in groups:
            pair = (user[0], user[3], groups[user[0]])
            if pair[1] != pair[2] and pair not in GROUP_MISMATCHES:
                failures.append(f'{pair[0]}: primary GID {pair[1]} differs from same-name group {pair[2]}')
    return failures

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('ports', type=Path)
    parser.add_argument('--base-etc', type=Path, default=Path('/usr/src/etc'))
    args = parser.parse_args()
    try: failures = check(args.ports, args.base_etc)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr); return 1
    if failures:
        print('\n'.join(failures), file=sys.stderr); return 1
    print('Port account IDs, free markers and primary groups: PASS')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
