#!/usr/bin/env python3
"""Exercise the packaging guard against a small fake package database."""
from pathlib import Path
import subprocess
import sys
import tempfile

checker = Path(sys.argv[1])
with tempfile.TemporaryDirectory(prefix='pico-dependency-test-') as temporary:
    root = Path(temporary)
    (root / 'lib').mkdir()
    (root / 'bin').mkdir()
    (root / 'lib' / 'libgood.so').write_text('registered library')
    (root / 'lib' / 'libunowned.so').write_text('unregistered library')
    (root / 'lib' / 'libalias.so').symlink_to('libgood.so')
    (root / 'bin' / 'python3').write_text('registered executable')
    pkg = root / 'pkg'
    pkg.write_text(f'''#!{sys.executable}
import os, sys
args = sys.argv[1:]
if args[:2] == ['which', '-q']:
    name = os.path.basename(args[2])
    owners = {{'libgood.so': 'good-1', 'python3': 'python-1'}}
    if name in owners:
        print(owners[name]); raise SystemExit(0)
    raise SystemExit(1)
if args[:2] == ['query', '%o']:
    origins = {{'good-1': 'devel/good', 'python-1': 'lang/python', 'versioned-1': 'devel/versioned'}}
    if args[2] in origins:
        print(origins[args[2]]); raise SystemExit(0)
    raise SystemExit(1)
if args[:2] == ['info', '-Eg'] and args[2] == 'versioned>=1':
    print('versioned-1'); raise SystemExit(0)
raise SystemExit(1)
''')
    pkg.chmod(0o755)

    def check(deps, expected):
        result = subprocess.run([sys.executable, str(checker), str(pkg), str(root), *deps],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if (result.returncode == 0) != expected:
            raise RuntimeError(f'guard gave {result.returncode} for {deps}: {result.stderr}')

    check(['libgood.so:devel/good', 'libalias.so:devel/good',
           str(root / 'bin' / 'python3') + ':lang/python',
           'versioned>=1:devel/versioned'], True)
    for dependency in ('libgood.so:wrong/origin', 'libmissing.so:devel/good',
                       'libunowned.so:devel/good', 'versioned>=2:devel/versioned',
                       'malformed'):
        check([dependency], False)
print('PICO_RUNTIME_DEPENDENCY_GUARD_TEST_PASS')
