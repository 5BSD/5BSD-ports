"""Exercise the staged ESP Bazel runner with a fake SDK and compiler."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

runner = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(prefix='esp-bazel-test=') as temp:
    root = Path(temp)
    sdk = root / 'sdk'
    (sdk / 'tools').mkdir(parents=True)
    (sdk / 'version.txt').write_text('6.0.1\n', encoding='utf-8')
    (sdk / 'tools' / 'idf.py').write_text('''\
import os
from pathlib import Path
import shutil
import sys
args = sys.argv[1:]
project = Path(args[args.index("-C") + 1])
out = Path(args[args.index("-B") + 1])
assert (project / "main/data=a.h").read_text() == "payload"
assert "-DIDF_TARGET=esp32c3" in args
assert os.environ["ESP_IDF_VERSION"] == "6.0"
assert os.environ["ESP_ROM_ELF_DIR"] == str(Path(os.environ["IDF_PATH"]).parent / "esp-rom-elfs") + "/"
assert shutil.which("python") == str(Path(os.environ["IDF_PYTHON_ENV_PATH"]) / "bin/python")
out.mkdir(parents=True, exist_ok=True)
(out / "firmware.bin").write_bytes(b"mock")
(out / "gdbinit").mkdir()
(out / "gdbinit" / "symbols").write_text("file " + str(out) + "/hello.elf\\n")
''', encoding='utf-8')
    toolchain = root / 'tools'
    toolchain.mkdir()
    (toolchain / 'riscv32-esp-elf-gcc').touch()
    source = root / 'input=file.h'
    source.write_text('payload', encoding='utf-8')
    output = root / 'output'
    command = [sys.executable, str(runner), '--sdk', str(sdk),
               '--toolchain', str(toolchain), '--tools-path', str(root),
               '--python-site', '', '--target', 'esp32c3', '--output', str(output),
               '--source-file', str(source), '--source-name', 'main/data=a.h']
    subprocess.run(command, check=True, env=os.environ.copy())
    assert (output / 'firmware.bin').read_bytes() == b'mock'
    assert (output / 'gdbinit/symbols').read_text() == 'file ./hello.elf\n'
    bad = subprocess.run(command[:-2], capture_output=True, text=True)
    assert bad.returncode != 0 and 'source file/name counts differ' in bad.stderr
print('ESP Bazel runner handles declared source paths and rejects malformed input')
