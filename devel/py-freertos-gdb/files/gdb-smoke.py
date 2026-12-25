"""Load staged FreeRTOS commands in a RISC-V-capable native GDB."""
import os
import sys

import gdb

sys.path.insert(0, os.environ['FREERTOS_GDB_SITE'])
import freertos_gdb  # noqa: F401

for name in ('freertos task', 'freertos queue', 'freertos semaphore', 'freertos timer'):
    text = gdb.execute('help ' + name, to_string=True)
    if not text.strip():
        raise RuntimeError('missing GDB help for ' + name)
print('FreeRTOS GDB commands registered')
