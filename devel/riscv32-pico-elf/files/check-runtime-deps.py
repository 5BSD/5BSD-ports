#!/usr/bin/env python3
"""Reject toolchain packages missing registered declared runtime dependencies."""
import os
from pathlib import Path
import shutil
import subprocess
import sys


def query(pkg, *args):
    return subprocess.run([pkg, *args], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, check=False)


def registered(pkg, localbase, pattern, origin):
    owners = []
    if any(op in pattern for op in '<>='):
        result = query(pkg, 'info', '-Eg', pattern)
        if result.returncode == 0:
            owners.extend(result.stdout.splitlines())
    else:
        if os.path.isabs(pattern):
            path = pattern
        elif pattern.startswith('lib') and '.so' in pattern:
            path = str(Path(localbase) / 'lib' / pattern)
        else:
            path = shutil.which(pattern)
        if not path or not os.path.exists(path):
            return False
        for candidate in dict.fromkeys((path, os.path.realpath(path))):
            result = query(pkg, 'which', '-q', candidate)
            if result.returncode == 0:
                owners.extend(result.stdout.splitlines())
    for owner in owners:
        result = query(pkg, 'query', '%o', owner.strip())
        if result.returncode == 0 and result.stdout.strip() == origin:
            return True
    return False


def main():
    if len(sys.argv) < 4:
        raise SystemExit('usage: check-runtime-deps.py PKG LOCALBASE DEPENDENCY...')
    pkg, localbase, *dependencies = sys.argv[1:]
    missing = []
    for dep in dependencies:
        pattern, sep, origin = dep.partition(':')
        origin = origin.split('@', 1)[0]
        if not sep or not pattern or not origin or not registered(pkg, localbase, pattern, origin):
            missing.append(dep)
    if missing:
        print('Cannot package the Pico toolchain with unregistered runtime dependencies:', file=sys.stderr)
        for dep in missing:
            print('  ' + dep, file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
