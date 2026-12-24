"""Verify every RISC-V ROM entry names an installed symbol file."""
import json
import os
from pathlib import Path
import subprocess
import sys

sdk = Path(sys.argv[1])
rom_dir = Path(sys.argv[2])
roms = json.loads((sdk / 'components/esp_rom/roms.json').read_text())
targets = ('esp32c2', 'esp32c3', 'esp32c5', 'esp32c6', 'esp32c61',
           'esp32h2', 'esp32h21', 'esp32h4', 'esp32p4', 'esp32s31')
env = os.environ.copy()
env['ESP_ROM_ELF_DIR'] = str(rom_dir) + '/'
for target in targets:
    result = subprocess.run(
        [sys.executable, str(sdk / 'components/esp_rom/gen_gdbinit.py'), target],
        env=env, check=True, capture_output=True, text=True,
    ).stdout
    if target not in roms:
        assert 'ROM ELF is not supported yet' in result, target
        continue
    for rom in roms[target]:
        path = rom_dir / f'{target}_rev{rom["rev"]}_rom.elf'
        assert path.is_file(), path
        assert str(path) in result, path
print('RISC-V ROM debug symbols match SDK manifest')
