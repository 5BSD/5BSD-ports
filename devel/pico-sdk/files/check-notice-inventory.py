#!/usr/bin/env python3
"""Compare inventoried Pico SDK files with a staged or installed SDK.

This checks known file contents only; it is not a license or completeness audit.
"""

import hashlib
import re
import sys
from pathlib import Path, PurePosixPath


def check(root: Path, inventory: Path, mode: str = "") -> int:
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
    if mode:
        for file in root.rglob("*"):
            if file.is_symlink() or not file.is_file():
                continue
            with file.open("rb") as stream:
                magic = stream.read(8)
            is_archive = magic == b"!<arch>\n"
            is_zip = magic[:4] in {b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"}
            is_media = magic.startswith((b"%PDF-", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
            selected = is_archive or (mode == "--reject-unlisted-binaries" and
                (is_zip or is_media or magic.startswith(b"\x7fELF") or file.suffix.lower() in {".bin", ".hex"}))
            if selected and PurePosixPath(file.relative_to(root).as_posix()) not in expected:
                failures.append(f"{file.relative_to(root)}: unlisted binary-screen file")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print(f"{len(expected)} inventoried files match; license review remains open")
    return 0


if __name__ == "__main__":
    modes = {"--reject-unlisted-ar", "--reject-unlisted-binaries"}
    if len(sys.argv) not in (3, 4) or (len(sys.argv) == 4 and sys.argv[3] not in modes):
        sys.exit(f"usage: {sys.argv[0]} SDK_ROOT INVENTORY [--reject-unlisted-ar|--reject-unlisted-binaries]")
    try:
        sys.exit(check(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3] if len(sys.argv) == 4 else ""))
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
