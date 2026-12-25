#!/usr/bin/env python3
"""Build a declared ESP-IDF project with the locally installed SDK."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sdk", required=True)
    parser.add_argument("--toolchain", required=True)
    parser.add_argument("--tools-path", required=True)
    parser.add_argument("--python-site", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--source-file", action="append", default=[])
    parser.add_argument("--source-name", action="append", default=[])
    args = parser.parse_args()
    if len(args.source_file) != len(args.source_name):
        parser.error("source file/name counts differ")
    output = Path(args.output).absolute()
    sdk = Path(args.sdk)
    idf = sdk / "tools" / "idf.py"
    compiler = Path(args.toolchain) / "riscv32-esp-elf-gcc"
    if not idf.is_file() or not compiler.is_file():
        parser.error("SDK idf.py or RISC-V compiler missing")
    with tempfile.TemporaryDirectory(prefix="bazel-esp-idf-") as tmp:
        project = Path(tmp) / "project"
        project.mkdir()
        for src, name in zip(args.source_file, args.source_name):
            rel = Path(name)
            if not name or rel.is_absolute() or ".." in rel.parts:
                parser.error("invalid source mapping")
            dest = project / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            dest.chmod(Path(src).stat().st_mode & 0o777)
        env = os.environ.copy()
        env["IDF_PATH"] = str(sdk)
        version = (sdk / "version.txt").read_text(encoding="utf-8").strip().lstrip("v")
        env["ESP_IDF_VERSION"] = ".".join(version.split(".")[:2])
        env["PATH"] = args.toolchain + ":/usr/local/bin:/usr/bin:/bin"
        env["HOME"] = tmp
        env["IDF_TOOLS_PATH"] = args.tools_path
        env["ESP_ROM_ELF_DIR"] = str(sdk.parent / "esp-rom-elfs") + "/"
        python_version = f"python{os.sys.version_info.major}.{os.sys.version_info.minor}"
        python_site = args.python_site or str(
            sdk.parent / "esp-idf-python" / "lib" / python_version / "site-packages"
        )
        env["PYTHONPATH"] = python_site
        python_env = Path(tmp) / "python-env"
        (python_env / "bin").mkdir(parents=True)
        (python_env / "bin" / "python").symlink_to(os.sys.executable)
        env["IDF_PYTHON_ENV_PATH"] = str(python_env)
        env["PATH"] = str(python_env / "bin") + ":" + env["PATH"]
        subprocess.run(
            [os.sys.executable, str(idf), "-C", str(project),
             "-B", str(output), "-DIDF_TARGET=" + args.target, "build"],
            env=env, check=True,
        )
        # CMake writes paths inside Bazel's disposable sandbox into these
        # scripts.  Make them usable from the output directory after the
        # action exits; other build-tree files are left as generated.
        gdbinit = output / "gdbinit"
        if gdbinit.is_dir():
            for script in gdbinit.iterdir():
                if script.is_file():
                    contents = script.read_text(encoding="utf-8")
                    script.write_text(contents.replace(str(output) + "/", "./"), encoding="utf-8")


if __name__ == "__main__":
    main()
