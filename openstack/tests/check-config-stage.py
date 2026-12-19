#!/usr/bin/env python3
"""Verify a staged service ships upstream configuration only as examples or samples."""
import csv
import pathlib
import sys


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ('nova', 'neutron'):
        raise SystemExit('usage: check-config-stage.py nova|neutron STAGED_PREFIX SITE_PACKAGES')
    name = sys.argv[1]
    prefix, site = (pathlib.Path(p).resolve() for p in sys.argv[2:])
    # Only @sample files (*.sample) may be staged under etc/<name>: the
    # package installs a copy of each, never over an administrator's file.
    etc = prefix / 'etc' / name
    live = [p for p in etc.rglob('*') if p.is_file() and p.suffix != '.sample'] if etc.exists() else []
    if live:
        raise SystemExit(f'{name}: staged live configuration would overwrite administrator files: {live[0]}')
    examples = prefix / 'share' / 'examples' / name
    expected = [examples / 'api-paste.ini', examples / 'rootwrap.conf']
    expected += list((examples / 'rootwrap.d').glob('*.filters'))
    if len(expected) < 3 or any(not p.is_file() for p in expected):
        raise SystemExit(f'{name}: missing upstream configuration examples')
    records = list(site.glob(f'{name}-*.dist-info/RECORD'))
    if len(records) != 1:
        raise SystemExit(f'{name}: expected one wheel RECORD')
    with records[0].open(newline='') as record:
        installed = {(site / row[0]).resolve() for row in csv.reader(record) if row}
    if not set(expected) <= installed:
        raise SystemExit(f'{name}: wheel RECORD does not list configuration examples')
    if any(p == prefix / 'etc' / name or prefix / 'etc' / name in p.parents for p in installed):
        raise SystemExit(f'{name}: wheel RECORD refers to live configuration')
    print(f'{name}: upstream configuration staged as examples; no live configuration staged')


if __name__ == '__main__':
    main()
