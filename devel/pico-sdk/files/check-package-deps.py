"""Reject SDK packages whose declared runtime dependencies are unregistered."""
import os
import shutil
import subprocess
import sys


def query(pkg, *arguments):
    return subprocess.run([pkg, *arguments], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, check=False)


def registered(pkg, pattern, origin):
    owners = []
    if any(operator in pattern for operator in '<>='):
        result = query(pkg, 'info', '-Eg', pattern)
        if result.returncode == 0:
            owners.extend(result.stdout.splitlines())
    else:
        path = pattern if os.path.isabs(pattern) else shutil.which(pattern)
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
    if len(sys.argv) < 3:
        raise SystemExit('usage: check-package-deps.py PKG DEPENDENCY...')
    pkg, *dependencies = sys.argv[1:]
    missing = []
    for dependency in dependencies:
        pattern, sep, origin = dependency.partition(':')
        origin = origin.split('@', 1)[0]
        if not sep or not pattern or not origin or not registered(pkg, pattern, origin):
            missing.append(dependency)
    if missing:
        print('Cannot create a Pico SDK package with unregistered runtime dependencies:',
              file=sys.stderr)
        for dependency in missing:
            print('  ' + dependency, file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
