"""Exercise the installed-host fingerprint used by the Bazel repository rule."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("host_state", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

with tempfile.TemporaryDirectory(prefix="bazel-host-state-") as temp:
    base = Path(temp)
    root = base / "sdk"
    root.mkdir()
    data = root / "input"
    data.write_bytes(b"first")
    first = module.fingerprint([str(root)], sys.executable)
    assert module.fingerprint([str(root)], sys.executable) == first
    data.write_bytes(b"other")  # Same size; content must still be tracked.
    second = module.fingerprint([str(root)], sys.executable)
    assert second != first
    data.chmod(0o700)
    third = module.fingerprint([str(root)], sys.executable)
    assert third != second
    outside = base / "outside"
    outside.mkdir()
    (outside / "target").write_bytes(b"one")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    linked = module.fingerprint([str(root)], sys.executable)
    (outside / "target").write_bytes(b"two")
    assert module.fingerprint([str(root)], sys.executable) != linked
    (outside / "cycle").symlink_to(root, target_is_directory=True)
    try:
        module.fingerprint([str(root)], sys.executable)
    except ValueError as error:
        assert "cycle" in str(error)
    else:
        raise AssertionError("directory cycle was not rejected")
    (outside / "cycle").unlink()
    (root / "broken").symlink_to(base / "missing")
    try:
        module.fingerprint([str(root)], sys.executable)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("broken symlink was not rejected")
    (root / "broken").unlink()
    os.mkfifo(root / "pipe")
    try:
        module.fingerprint([str(root)], sys.executable)
    except ValueError as error:
        assert "unsupported" in str(error)
    else:
        raise AssertionError("special file was not rejected")
print("host-state fingerprint tracks content, modes and symlink targets")
