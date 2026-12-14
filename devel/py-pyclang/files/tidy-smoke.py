import json
import os
from pathlib import Path
import subprocess
import sys

from pyclang.runner import Runner

work = Path(sys.argv[1])
llvm = Path(sys.argv[2])
compiler = sys.argv[3]
work.mkdir(parents=True, exist_ok=True)
source = work / "example.c"
source.write_text("int add(int a, int b) { return a + b; }\n")
(work / "compile_commands.json").write_text(json.dumps([{
    "directory": str(work),
    "command": f"{compiler} -c example.c -o example.o",
    "file": "example.c",
}]))
# Exercise the FreeBSD LLVM fallback without relying on a user PATH entry.
os.environ["PATH"] = "/usr/bin:/bin"
runner = Runner(dirs=[str(work)], build_dir=str(work))
command = runner.run_clang_tidy_py_cmd
assert str(llvm / "bin/run-clang-tidy") in command
assert f"-clang-tidy-binary={llvm}/bin/clang-tidy" in command
subprocess.run(command + ["-p", str(work), "-checks=bugprone-*", str(source)], check=True)
