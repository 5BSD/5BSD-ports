#!/usr/bin/env python3
"""Check that the local Bazel rule covers the SDK's RISC-V targets."""
import ast
from pathlib import Path
import sys


def literal_lists(path, names):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    result = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in names:
                    result[target.id] = set(ast.literal_eval(node.value))
    if result.keys() != names:
        raise SystemExit(f"missing target lists in {path}")
    return result


sdk, rule = map(Path, sys.argv[1:])
upstream = literal_lists(sdk / "tools/idf_py_actions/constants.py", {"SUPPORTED_TARGETS", "PREVIEW_TARGETS"})
listed = literal_lists(rule, {"_RISCV_TARGETS"})["_RISCV_TARGETS"]
expected = set()
for target in upstream["SUPPORTED_TARGETS"] | upstream["PREVIEW_TARGETS"]:
    toolchain = sdk / "tools/cmake" / f"toolchain-{target}.cmake"
    if toolchain.is_file() and "riscv32-esp-elf-" in toolchain.read_text(encoding="utf-8"):
        expected.add(target)
if listed != expected:
    raise SystemExit(f"Bazel target mismatch: missing={sorted(expected - listed)}, extra={sorted(listed - expected)}")
print("Bazel RISC-V targets match SDK:", ", ".join(sorted(listed)))
print("Preview targets:", ", ".join(sorted(listed & upstream["PREVIEW_TARGETS"])))
