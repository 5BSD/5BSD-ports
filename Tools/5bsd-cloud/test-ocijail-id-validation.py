#!/usr/bin/env python3
"""Compile actual patched OCIjail process constructor; no jail or credentials are changed."""
import argparse
from pathlib import Path
import subprocess
import tempfile

p = argparse.ArgumentParser()
p.add_argument('--source', required=True, type=Path, help='patched OCIjail source root')
p.add_argument('--json-include', required=True, type=Path)
p.add_argument('--cli-include', required=True, type=Path)
p.add_argument('--cxx', default='c++')
a = p.parse_args()
fixture = Path(__file__).resolve().with_name('ocijail-id-validation-test.cpp')
with tempfile.TemporaryDirectory(prefix='ocijail-user-test-') as tmp:
    binary = Path(tmp) / 'test'
    cmd = ['nice', '-n', '20', a.cxx, '-std=c++20', '-O0',
           '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
           '-Wno-deprecated-literal-operator', '-I' + str(a.source),
           '-I' + str(a.json_include), '-I' + str(a.cli_include),
           str(a.source / 'ocijail/process.cpp'), str(fixture), '-o', str(binary)]
    subprocess.run(cmd, check=True, timeout=180)
    subprocess.run([str(binary)], check=True, timeout=15)
print('PASS: OCI uid and gid integer boundaries and invalid inputs')
