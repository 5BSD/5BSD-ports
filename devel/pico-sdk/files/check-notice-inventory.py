#!/usr/bin/env python3
"""Compare inventoried Pico SDK notices with a staged or installed SDK.

This checks known file contents only; it is not a license or completeness audit.
"""

import hashlib
import re
import sys
from pathlib import Path, PurePosixPath


def check(root: Path, inventory: Path) -> int:
    expected = {}
    digest = None
    remaining = 0
    for line in inventory.read_text(encoding="utf-8").splitlines():
        if line.startswith("SHA256 "):
            if remaining:
                raise ValueError("inventory group has fewer paths than declared")
            match = re.fullmatch(r"SHA256 ([0-9a-f]{64}) COUNT ([1-9][0-9]*)", line)
            if not match:
                raise ValueError(f"invalid inventory group: {line}")
            digest, count = match.groups()
            remaining = int(count)
        elif line.startswith("  "):
            path = PurePosixPath(line[2:])
            if not digest or not remaining or path.is_absolute() or ".." in path.parts:
                raise ValueError(f"invalid inventory path: {line}")
            if path in expected:
                raise ValueError(f"duplicate inventory path: {path}")
            expected[path] = digest
            remaining -= 1
    if remaining or not expected:
        raise ValueError("incomplete or empty notice inventory")

    failures = []
    for path, wanted in expected.items():
        file = root.joinpath(*path.parts)
        try:
            actual = hashlib.sha256(file.read_bytes()).hexdigest()
        except OSError as exc:
            failures.append(f"{path}: {exc}")
            continue
        if actual != wanted:
            failures.append(f"{path}: SHA-256 mismatch")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print(f"{len(expected)} inventoried notice files match; license review remains open")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} SDK_ROOT INVENTORY")
    try:
        sys.exit(check(Path(sys.argv[1]), Path(sys.argv[2])))
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
