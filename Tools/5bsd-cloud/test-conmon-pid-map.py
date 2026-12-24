#!/usr/bin/env python3.12
"""Compile and run PID-map and actual child-dispatch tests against patched source."""
import argparse
from pathlib import Path
import shlex
import subprocess
import tempfile

p = argparse.ArgumentParser()
p.add_argument('--source', required=True, type=Path)
a = p.parse_args()
src = a.source.resolve() / 'src'
tools = Path(__file__).resolve().parent
cflags = shlex.split(subprocess.check_output(['pkgconf', '--cflags', 'glib-2.0'], text=True))
libs = shlex.split(subprocess.check_output(['pkgconf', '--libs', 'glib-2.0'], text=True))
with tempfile.TemporaryDirectory(prefix='conmon-pid-test-') as tmp:
    for name in ('conmon-pid-map-test', 'conmon-pid-dispatch-test'):
        binary = str(Path(tmp) / name)
        subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                        '-ffunction-sections', '-fdata-sections', '-I' + str(src),
                        *cflags, str(tools / (name + '.c')), '-Wl,--gc-sections',
                        '-o', binary, *libs], check=True)
        subprocess.run([binary], check=True)
