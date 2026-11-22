#!/usr/local/bin/python3.12
"""Offline scoped signal tests: compile actual patched runtime code; no jail calls."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True, help='patched WRKSRC')
    parser.add_argument('--json-include', type=Path, required=True, help='WRKDIR/headers/include')
    parser.add_argument('--cxx', default=os.environ.get('CXX', 'c++'))
    args = parser.parse_args()
    source = args.source.resolve() / 'ocijail'
    fixtures = Path(__file__).resolve().with_name('ocijail-signal-test-fixtures')
    names = ['kill.cpp', 'kill.h', 'delete.cpp', 'scoped_signal.h',
             'scoped_jail.h', 'waitable_children.h']
    before = {name: (source / name).read_bytes() for name in names}
    if not (args.json_include / 'nlohmann/json.hpp').is_file():
        parser.error('--json-include must contain nlohmann/json.hpp')
    with tempfile.TemporaryDirectory(prefix='ocijail-signal-test-') as temporary:
        work = Path(temporary)
        (work / 'ocijail').mkdir()
        shutil.copyfile(fixtures / 'main.h', work / 'ocijail/main.h')
        for name in ['test_helper.cpp', 'test_run.cpp', 'test_delete_prefix.h',
                     'test_delete_suffix.h', 'scoped_jail.h']:
            shutil.copyfile(fixtures / name, work / name)
        # Quoted includes resolve to stubs only for state/jail APIs. Both actual
        # kill.cpp and kill.h (including member initialization) are compiled.
        for name in ['kill.cpp', 'kill.h', 'scoped_signal.h', 'waitable_children.h']:
            (work / name).write_bytes(before[name])
        # No copied implementation fixture: strip only includes from THIS
        # source's delete.cpp; keep its entire actual implementation body.
        body = '\n'.join(line for line in before['delete.cpp'].decode().splitlines()
                         if not line.startswith('#include'))
        (work / 'test_delete.cpp').write_text(
            '#include "test_delete_prefix.h"\n' + body +
            '\n#include "test_delete_suffix.h"\n')
        flags = ['nice', '-n', '20', args.cxx, '-std=c++20', '-Wall', '-Wextra',
                 '-Werror', '-I', str(work), '-isystem', str(args.json_include.resolve())]
        groups = [
            ('helper', ['test_helper.cpp'], []),
            ('kill-run', ['test_run.cpp', 'kill.cpp'], ['-Wl,--wrap=kill']),
            ('delete-run', ['test_delete.cpp'], ['-Wno-unused-variable', '-Wl,--wrap=kill']),
        ]
        for group, inputs, extra in groups:
            output = work / group
            subprocess.run(flags + inputs + extra + ['-o', str(output)], cwd=work, check=True)
            subprocess.run([str(output)], cwd=work, check=True)
        for name, data in before.items():
            if (source / name).read_bytes() != data:
                raise RuntimeError('source changed during tests: ' + name)
        print('PASS 3 offline native groups; actual source SHA256:')
        for name, data in before.items():
            print(hashlib.sha256(data).hexdigest(), name)
        print('No live jail or real signal exercised; package/guest qualification remains required.')


if __name__ == '__main__':
    main()
