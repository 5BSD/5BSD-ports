#!/usr/bin/env python3
"""Exercise archive inventory detection without modifying the SDK."""
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

checker = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp) / "sdk"
    root.mkdir()
    archive = root / "known.a"
    archive.write_bytes(b"!<arch>\nknown")
    inventory = Path(temp) / "inventory"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    inventory.write_text(f"SHA256 {digest} COUNT 1\n  known.a\n")

    def run(*args):
        return subprocess.run(
            [sys.executable, str(checker), str(root), str(inventory), *args],
            capture_output=True, text=True, check=False,
        )

    assert run("--reject-unlisted-ar").returncode == 0
    (root / "new.a").write_bytes(b"!<arch>\nnew")
    result = run("--reject-unlisted-ar")
    assert result.returncode != 0 and "new.a: unlisted ar archive" in result.stderr
    assert run().returncode == 0
    (root / "new.a").unlink()
    archive.write_bytes(b"!<arch>\nmodified")
    result = run("--reject-unlisted-ar")
    assert result.returncode != 0 and "SHA-256 mismatch" in result.stderr
print("notice inventory detects modified and new archives")
