#!/usr/bin/env python3
"""Check the launcher's installed debugger environment without hardware."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

template = Path(sys.argv[1]).read_text()
with tempfile.TemporaryDirectory() as temp:
    prefix = Path(temp)
    python = prefix / 'share/esp-idf-python/bin/python'
    python.parent.mkdir(parents=True)
    python.write_text('#!' + sys.executable + '\n'
                      'import json, os\n'
                      'print(json.dumps(dict(os.environ)))\n')
    python.chmod(0o755)
    launcher = prefix / 'esp-idf'
    launcher.write_text(template.replace('%%PREFIX%%', temp)
                        .replace('%%IDF_SERIES%%', '6.0')
                        .replace('%%PYTHON_VER%%', '3.11'))
    env = os.environ.copy()
    env.pop('OPENOCD_SCRIPTS', None)
    for override in (None, '/custom/openocd/scripts'):
        if override is not None:
            env['OPENOCD_SCRIPTS'] = override
        actual = json.loads(subprocess.check_output(['/bin/sh', str(launcher)], env=env))
        assert actual['OPENOCD_SCRIPTS'] == (override or str(prefix / 'esp-openocd/share/openocd/scripts'))
        assert actual['PATH'].split(':')[0] == str(prefix / 'esp-openocd/bin')
        assert actual['PATH'].split(':')[1] == str(prefix / 'riscv32-esp-elf-idf61/bin')
print('launcher debugger paths: OK')
