#!/usr/bin/env python3
"""Check counter widths and a missing optional temperature limit."""
import os
import subprocess
import sys

library, site = sys.argv[1:]
probe = r'''
import psutil
import psutil._psutil_bsd as bsd
import os
value = 42 if os.environ["PSUTIL_TEST_WIDTH"] == "4" else 0x10000002a
stats = psutil.cpu_stats()
assert (stats.ctx_switches, stats.interrupts, stats.soft_interrupts, stats.syscalls) == (value,) * 4
swap = psutil.swap_memory()
assert swap.sin == value * 2 and swap.sout == value * 2
assert bsd.sensors_cpu_temperature(0) == (26, -273)
'''
for width in ("4", "8"):
    env = os.environ.copy()
    env.update(LD_PRELOAD=library, PSUTIL_TEST_WIDTH=width, PYTHONPATH=site,
               PYTHONDONTWRITEBYTECODE="1")
    subprocess.run([sys.executable, "-c", probe], env=env, check=True)
env["PSUTIL_TEST_WIDTH"] = "2"
invalid_width = '''
import psutil
try:
    psutil.cpu_stats()
except RuntimeError as error:
    assert "unexpected size 2" in str(error)
else:
    raise AssertionError("invalid counter size was accepted")
'''
subprocess.run([sys.executable, "-c", invalid_width], env=env, check=True)
print("FreeBSD 32/64-bit counters and missing temperature limit passed")
