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
    for name, data in (("new.a", b"!<arch>\nnew"), ("new.elf", b"\x7fELFnew"),
                       ("new.bin", b"fixture"), ("new.HEX", b":00000001FF"),
                       ("new.data", b"PK\x03\x04fixture"),
                       ("empty.zip", b"PK\x05\x06fixture"),
                       ("spanned.data", b"PK\x07\x08fixture"),
                       ("picture.data", b"\x89PNG\r\n\x1a\nfixture"),
                       ("photo.data", b"\xff\xd8\xfffixture"),
                       ("document.data", b"%PDF-fixture")):
        file = root / name
        file.write_bytes(data)
        result = run("--reject-unlisted-binaries")
        assert result.returncode != 0 and f"{name}: unlisted binary-screen file" in result.stderr
        assert run().returncode == 0
        if name == "new.a":
            assert run("--reject-unlisted-ar").returncode != 0
        else:
            assert run("--reject-unlisted-ar").returncode == 0
        file.unlink()
    archive.write_bytes(b"!<arch>\nmodified")
    result = run("--reject-unlisted-ar")
    assert result.returncode != 0 and "SHA-256 mismatch" in result.stderr
print("notice inventory detects modified and new screened files")
