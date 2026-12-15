#!/usr/bin/env python3
"""Fingerprint explicitly selected local build inputs for Bazel."""
import argparse
import hashlib
import os
import stat
import sys


def fingerprint(roots, python):
    digest = hashlib.sha256()

    def record(tag, value):
        data = os.fsencode(value)
        digest.update(tag + len(data).to_bytes(8, "big") + data)

    def snapshot(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid,
                st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    def walk(path, logical, ancestors):
        before_link = os.lstat(path)
        if stat.S_ISLNK(before_link.st_mode):
            record(b"L", logical)
            record(b"T", os.readlink(path))
            before = os.stat(path)
        else:
            before = before_link
        record(b"P", logical)
        record(b"M", f"{before.st_mode}:{before.st_uid}:{before.st_gid}")
        if stat.S_ISDIR(before.st_mode):
            identity = (before.st_dev, before.st_ino)
            if identity in ancestors:
                raise ValueError(f"directory symlink cycle: {path}")
            record(b"D", "")
            with os.scandir(path) as entries:
                names = sorted((entry.name for entry in entries), key=os.fsencode)
            for name in names:
                walk(os.path.join(path, name), logical + "/" + name,
                     ancestors | {identity})
        elif stat.S_ISREG(before.st_mode):
            record(b"F", str(before.st_size))
            with open(path, "rb") as stream:
                while True:
                    block = stream.read(1024 * 1024)
                    if not block:
                        break
                    digest.update(block)
        else:
            raise ValueError(f"unsupported non-file input: {path}")
        if snapshot(before) != snapshot(os.stat(path)):
            raise ValueError(f"input changed while hashing: {path}")
        if snapshot(before_link) != snapshot(os.lstat(path)):
            raise ValueError(f"link changed while hashing: {path}")

    for path in roots + [python]:
        if not os.path.isabs(path):
            raise ValueError(f"input must be an absolute path: {path}")
        record(b"R", path)
        walk(path, path, set())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", required=True)
    parser.add_argument("roots", nargs="+")
    args = parser.parse_args()
    try:
        print(fingerprint(args.roots, args.python))
    except (OSError, ValueError) as error:
        print(f"host input fingerprint failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
