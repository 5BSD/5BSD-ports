"""Exercise the staged Pico Bazel runner with mock host tools."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

runner = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(prefix='pico-bazel-test=') as temp:
    root = Path(temp)
    sdk = root / 'sdk'
    sdk.mkdir()
    (sdk / 'pico_sdk_init.cmake').touch()
    toolchain = root / 'toolchain'
    toolchain.mkdir()
    host = root / 'host'
    (host / 'bin').mkdir(parents=True)
    cmake = host / 'bin' / 'cmake'
    cmake.write_text('''#!/bin/sh
if [ "$1" = --build ]; then
    test -f "$2/configured" || exit 1
    printf mock > "$2/firmware.uf2"
    exit 0
fi
[ "$1" = -S ] && [ "$3" = -B ] || exit 1
test "$(cat "$2/main/data=a.h")" = payload || exit 1
case " $* " in
    *" -DPICO_PLATFORM=$EXPECT_PLATFORM "*" -DPICO_GCC_TRIPLE=$EXPECT_TRIPLE "*) ;;
    *) exit 1;;
esac
mkdir -p "$4"
touch "$4/configured"
''', encoding='utf-8')
    cmake.chmod(0o755)
    ninja = host / 'bin' / 'ninja'
    ninja.touch()
    source = root / 'input=file.h'
    source.write_text('payload', encoding='utf-8')
    for platform, triple in [('rp2350-riscv', 'riscv32-pico-elf'),
                             ('rp2350-arm-s', 'arm-none-eabi')]:
        (toolchain / (triple + '-gcc')).touch()
        output = root / platform
        command = [sys.executable, str(runner), '--sdk-path', str(sdk),
                   '--toolchain-bin', str(toolchain), '--cmake', str(cmake),
                   '--ninja', str(ninja), '--host-prefix', str(host),
                   '--board', 'pico2', '--platform', platform, '--triple', triple,
                   '--output', str(output), '--source-file', str(source),
                   '--source-name', 'main/data=a.h']
        env = os.environ.copy()
        env['EXPECT_PLATFORM'] = platform
        env['EXPECT_TRIPLE'] = triple
        subprocess.run(command, check=True, env=env)
        assert (output / 'firmware.uf2').read_bytes() == b'mock'
        bad = subprocess.run(command[:-1] + ['../escape'], env=env,
                             capture_output=True, text=True)
        assert bad.returncode != 0 and 'invalid source name' in bad.stderr
print('Pico Bazel runner passes both platform mocks and rejects unsafe paths')
