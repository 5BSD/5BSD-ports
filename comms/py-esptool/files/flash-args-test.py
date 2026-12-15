"""Check ESP-IDF-style flash argument files with the staged esptool CLI."""
from pathlib import Path
import subprocess
import sys
import tempfile

esptool = Path(sys.argv[1]).resolve()
images = Path(sys.argv[2]).resolve()
with tempfile.TemporaryDirectory(prefix='esptool-flash-args-') as temp:
    root = Path(temp)
    (root / 'bootloader').mkdir()
    (root / 'partition_table').mkdir()
    bootloader = (images / 'bootloader_esp32c3.bin').read_bytes()
    partition = b'partition-test-data' * 32
    application = b'application-test-data' * 64
    (root / 'bootloader/bootloader.bin').write_bytes(bootloader)
    (root / 'partition_table/partition-table.bin').write_bytes(partition)
    (root / 'app.bin').write_bytes(application)
    (root / 'flash_args').write_text(
        '--flash-mode dio --flash-freq 80m --flash-size 2MB\n'
        '0x0 bootloader/bootloader.bin\n'
        '0x8000 partition_table/partition-table.bin\n'
        '0x10000 app.bin\n', encoding='utf-8')
    base = [sys.executable, str(esptool), '--chip', 'esp32c3']
    subprocess.run(base + ['merge-bin', '--output', 'merged.bin', '@flash_args'],
                   cwd=root, check=True, timeout=120)
    merged = (root / 'merged.bin').read_bytes()
    # Flash settings update header bytes 2-3 and the image's trailing digest.
    if len(bootloader) < 36 or merged[:2] != bootloader[:2] or merged[4:len(bootloader) - 32] != bootloader[4:-32]:
        raise AssertionError('merged bootloader differs outside its header and digest')
    if merged[0x8000:0x8000 + len(partition)] != partition:
        raise AssertionError('partition data is missing at the requested offset')
    if merged[0x10000:0x10000 + len(application)] != application:
        raise AssertionError('application data is missing at the requested offset')
    missing = root / 'missing-serial-device'
    result = subprocess.run(base + ['--port', str(missing), 'write-flash', '@flash_args'],
                            cwd=root, capture_output=True, text=True, timeout=120)
    output = result.stdout + result.stderr
    if result.returncode == 0 or 'Could not open' not in output or str(missing) not in output:
        raise AssertionError('write-flash did not reach the expected missing-device error')
print('esptool consumes ESP-IDF flash argument files and rejects a missing device')
