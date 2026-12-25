"""Load the staged driver helper in a RISC-V-capable native GDB."""
import os
import sys

import gdb

sys.path.insert(0, os.environ['IDF_DRIVERS_GDB_SITE'])
import idf_drivers_gdb  # noqa: F401

help_text = gdb.execute('help framebuffer_display', to_string=True)
if 'framebuffer' not in help_text.lower():
    raise RuntimeError('framebuffer_display command was not registered')
print('ESP-IDF driver GDB command registered')
