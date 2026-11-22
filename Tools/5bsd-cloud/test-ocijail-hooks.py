#!/usr/bin/env python3
"""Compile actual hook.cpp and executor with only app/state report/log test boundaries."""
import argparse
from pathlib import Path
import subprocess
import tempfile
p=argparse.ArgumentParser()
p.add_argument('--source',type=Path,required=True)
p.add_argument('--json-include',type=Path,required=True)
p.add_argument('--cxx',default='c++')
a=p.parse_args()
r=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory(prefix='ocijail-hooks-') as tmp:
 w=Path(tmp);(w/'run').mkdir();(w/'ocijail').mkdir()
 (w/'ocijail/main.h').write_bytes((r/'ocijail-hook-test-main.h').read_bytes())
 subprocess.run(['nice','-n','20',a.cxx,'-std=c++20','-Wall','-Wextra','-Werror',
                 '-Wno-deprecated-literal-operator','-I'+str(w),'-I'+str(a.source),
                 '-I'+str(a.json_include),str(a.source/'ocijail/hook.cpp'),
                 str(r/'ocijail-hook-test.cpp'),'-o',str(w/'hooks')],check=True,timeout=120)
 subprocess.run([str(w/'hooks'),str(w/'run')],check=True,timeout=60)

 source=(a.source/'ocijail/create.cpp').read_text()
 body=source[source.index('        struct stat original_lock;'):source.index('        char status = 1;')]
 ordering=(r/'ocijail-hook-order-test.cpp.in').read_text().replace('@CREATE_PARENT_SETUP@',body)
 (w/'order.cpp').write_text(ordering)
 subprocess.run(['nice','-n','20',a.cxx,'-std=c++20','-Wall','-Wextra','-Werror',str(w/'order.cpp'),'-o',str(w/'order')],check=True,timeout=60)
 subprocess.run([str(w/'order')],check=True,timeout=15)
 # Relocation regression: deprecated prestart must no longer run in start.
 if '\"prestart\"' in (a.source/'ocijail/start.cpp').read_text():
  raise AssertionError('prestart still present in start operation')
 print('3 actual create-parent hook-order/cleanup groups PASS; start relocation check PASS')
