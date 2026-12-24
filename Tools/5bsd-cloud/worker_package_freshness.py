"""Check selected port-built package identities against a ports checkout."""
import base64
import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path
from worker_packages import REQUIRED_PACKAGE_ORIGINS


def should_check_port(name: str, archive: Path) -> bool:
    """Required runtime ports are checked even when sourced from pkg cache."""
    archive = archive.resolve()
    return name in REQUIRED_PACKAGE_ORIGINS or archive.is_relative_to("/usr/obj")


def port_input_sha256(port: Path) -> str:
    """Hash the static port input tree, excluding generated work and VCS data."""
    records = []
    ignored = {".git", "work", "work-stage", "work-staging"}
    for base, dirs, names in os.walk(port, topdown=True, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in ignored)
        names = sorted(names)
        for name in list(dirs):
            path = Path(base) / name
            if path.is_symlink():
                dirs.remove(name)
                names.append(name)
        for name in dirs + sorted(names):
            path = Path(base) / name
            info = path.lstat()
            record = {"path": path.relative_to(port).as_posix(),
                      "mode": stat.S_IMODE(info.st_mode)}
            if stat.S_ISREG(info.st_mode):
                record.update(type="file", size=info.st_size,
                              sha256=_hash_file(path))
            elif stat.S_ISDIR(info.st_mode):
                record["type"] = "directory"
            elif stat.S_ISLNK(info.st_mode):
                target = os.fsencode(os.readlink(path))
                record.update(type="symlink", target_b64=base64.b64encode(target).decode("ascii"),
                              sha256=hashlib.sha256(target).hexdigest())
            else:
                record.update(type="special", rdev=info.st_rdev)
            records.append(record)
    encoded = json.dumps(sorted(records, key=lambda item: item["path"]),
                         sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_port_package(name: str, version: str, port: Path) -> dict:
    """Require a manifest identity to equal the maintained port's PKGNAME."""
    port = port.resolve()
    if not (port / "Makefile").is_file():
        raise ValueError(f"unavailable custom package port: {port}")
    expected = subprocess.check_output(
        ["make", "-C", str(port), "-V", "PKGNAME"], text=True
    ).strip()
    actual = f"{name}-{version}"
    if not expected or expected != actual:
        raise ValueError(
            f"stale custom package {name}: selected {actual}, maintained port expects {expected or '<empty>'}"
        )
    return {
        "name": name,
        "version": version,
        "pkgname": expected,
        "port": str(port),
        "port_input_sha256": port_input_sha256(port),
        "check": "VERSION_FRESHNESS_ONLY_NOT_BUILD_PROVENANCE",
    }
