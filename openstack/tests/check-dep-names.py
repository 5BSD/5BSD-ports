#!/usr/bin/env python3
"""Check that each dependency pattern names the package its origin builds.

usage: check-dep-names.py PORTSDIR ORIGIN[@FLAVOR]...

A pattern such as py312-Flask>=1.0.2:www/py-flask never matches the
installed py312-flask, so the ports framework tries to build the origin
again (found by the guest packaging run OS-P12-1).  This compares the name
part of every BUILD/RUN/TEST_DEPENDS pattern with the origin's PKGBASE."""
import os
import re
import subprocess
import sys

portsdir = sys.argv[1]
cache = {}


def make(origin, *variables):
    o, _, flavor = origin.partition('@')
    argv = ['make', '-C', os.path.join(portsdir, o), 'PORTSDIR=' + portsdir, 'TRYBROKEN=yes']
    if flavor:
        argv.append('FLAVOR=' + flavor)
    for v in variables:
        argv += ['-V', v]
    return subprocess.run(argv, capture_output=True, text=True, check=True).stdout


def pkgbase(origin):
    if origin not in cache:
        cache[origin] = make(origin, 'PKGBASE').strip()
    return cache[origin]


bad = 0
for port in sys.argv[2:]:
    for token in make(port, 'BUILD_DEPENDS', 'RUN_DEPENDS', 'TEST_DEPENDS').split():
        pattern, _, origin = token.partition(':')
        # Absolute paths are files and names without a version bound are
        # commands looked up in PATH; only versioned patterns name packages.
        if pattern.startswith('/') or not origin or not re.search(r'[<>=]', pattern):
            continue
        name = re.split(r'[<>=]', pattern)[0]
        origin = origin.replace(portsdir.rstrip('/') + '/', '')
        if name != pkgbase(origin):
            print('%s: %s names %s, but %s builds %s'
                  % (port, pattern, name, origin, pkgbase(origin)))
            bad += 1
print('%d mismatched dependency name(s)' % bad)
sys.exit(1 if bad else 0)
