"""Check ESP32-C3 core inspection using the staged coredump package."""
import os
from pathlib import Path
import re
import subprocess
import sys

fixtures = Path(sys.argv[1])
gdb = sys.argv[2]
command = [sys.executable, '-m', 'esp_coredump', '--chip', 'esp32c3',
           '--gdb-timeout-sec', '60', 'info_corefile', '--gdb', gdb,
           '--core', str(fixtures / 'esp32c3/coredump.b64'),
           '--core-format', 'b64',
           str(fixtures / 'test_apps/built_apps/esp32c3.elf')]
env = os.environ.copy()
env["NO_COLOR"] = "1"
env["TERM"] = "dumb"
env.pop("FORCE_COLOR", None)
result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, timeout=180, env=env)
output = result.stdout
checks = [r"Crashed task handle: 0x3fc8ec30, name: 'main'",
          r'\bra\s+0x4038368e\b',
          r'\bpc\s+0x40380698\b',
          r'#0\s+panic_abort\b',
          r'ESP32 CORE DUMP END']
missing = [pattern for pattern in checks if not re.search(pattern, output)]
if result.returncode != 0 or missing or 'Traceback (most recent call last)' in output:
    print(output, file=sys.stderr)
    raise SystemExit(f'ESP32-C3 GDB inspection failed (exit {result.returncode}; missing {missing})')
print('ESP32-C3 core dump: task, registers and stack recovered')
