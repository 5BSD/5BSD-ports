#!/usr/bin/env python3
"""Compare OpenStack service source requirements with their ports declarations.

Run with a Python 3 interpreter and a distdir containing the exact port
archives: check-service-deps.py /usr/obj/5BSD-ports /path/to/distfiles.
This checks names and origins, not version satisfiability or runtime support.
"""
import hashlib
import pathlib
import re
import subprocess
import sys
import tarfile

SERIES = {'glance': ('glance', '33.0.0', set()),
          'keystone': ('keystone', '30.0.0', set()),
          'nova': ('nova', '34.1.0', set()),
          'neutron': ('neutron', '29.0.0', set()),
          'placement': ('openstack_placement', '16.0.0', set())}
# Services whose guest qualification passed (README.5BSD "Finish progress");
# every other service must stay BROKEN.
QUALIFIED = {'glance', 'keystone', 'placement', 'neutron', 'nova'}


def canonical(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def main():
    if len(sys.argv) != 3:
        raise SystemExit('usage: check-service-deps.py PORTSDIR DISTDIR')
    ports, distdir = map(pathlib.Path, sys.argv[1:])
    for name, (distname, version, expected_missing) in SERIES.items():
        port = ports / 'openstack' / ('py-' + name)
        archive = distdir / f'{distname}-{version}.tar.gz'
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        expected = re.search(r'^SHA256 \([^\n]+\) = ([0-9a-f]{64})$',
                             (port / 'distinfo').read_text(), re.M)
        if not expected or digest != expected.group(1):
            raise SystemExit(f'{name}: distfile checksum mismatch')
        with tarfile.open(archive, 'r:gz') as src:
            contents = src.extractfile(f'{distname}-{version}/requirements.txt')
            lines = contents.read().decode().splitlines()
        requirements = set()
        for line in lines:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            match = re.match(r'([A-Za-z0-9_.-]+)', line)
            if not match:
                raise SystemExit(f'{name}: unrecognized requirement: {line}')
            requirements.add(canonical(match.group(1)))
        broken = run('make', '-C', str(port), 'PORTSDIR=' + str(ports), '-V', 'BROKEN')
        if name in QUALIFIED and broken:
            raise SystemExit(f'{name}: qualified service is still marked BROKEN')
        if name not in QUALIFIED and not broken:
            raise SystemExit(f'{name}: service must remain marked BROKEN')
        depends = run('make', '-C', str(port), 'PORTSDIR=' + str(ports),
                      'TRYBROKEN=yes', '-V', 'RUN_DEPENDS')
        present = set()
        for item in depends.split():
            if ':' not in item:
                continue
            package, origin = item.split(':', 1)
            origin = origin.split('@', 1)[0]
            if not (ports / origin / 'Makefile').is_file():
                raise SystemExit(f'{name}: missing declared origin {origin}')
            match = re.match(r'py\d+-(.+?)(?:[<>=]|$)', package)
            if match:
                present.add(canonical(match.group(1)))
        if name in ('glance', 'nova', 'neutron') and 'cotyledon' not in present:
            raise SystemExit(f'{name}: oslo.service threading extra missing cotyledon')
        if 'sqlalchemy20' in present:
            present.add('sqlalchemy')
        missing = requirements - present
        if missing != expected_missing:
            raise SystemExit(f'{name}: expected missing {sorted(expected_missing)}, '
                             f'found {sorted(missing)}')
        print(f'{name}: checksum, BROKEN state and {len(requirements) - len(missing)} '
              f'of {len(requirements)} direct requirements verified; '
              f'unmapped: {", ".join(sorted(missing)) or "none"}')


if __name__ == '__main__':
    main()
