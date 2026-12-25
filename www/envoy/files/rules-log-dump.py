#!/usr/bin/env -S python3 -I
"""Decode Bazel's --experimental_workspace_rules_log_file into JSON lines.

The file is a sequence of varint-length-prefixed WorkspaceEvent protobuf
messages (src/main/java/com/google/devtools/build/lib/bazel/debug/
workspace_log.proto).  Only the wire format is decoded here; field numbers
are named for the events this port cares about.
"""
import json
import sys

# The "event" oneof of WorkspaceEvent.
EVENTS = {3: "execute", 4: "download", 5: "download_and_extract", 6: "file",
          7: "os", 8: "symlink", 9: "template", 10: "which", 11: "extract",
          12: "read", 13: "delete", 14: "patch", 15: "rename",
          16: "load_wasm", 17: "execute_wasm"}


def varint(buf, pos):
    shift = value = 0
    while True:
        b = buf[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value, pos
        shift += 7


def fields(buf):
    pos = 0
    out = []
    while pos < len(buf):
        key, pos = varint(buf, pos)
        num, wt = key >> 3, key & 7
        if wt == 0:
            val, pos = varint(buf, pos)
        elif wt == 2:
            ln, pos = varint(buf, pos)
            val = buf[pos:pos + ln]
            if len(val) != ln:
                raise ValueError("short field")
            pos += ln
        elif wt == 1:
            val = buf[pos:pos + 8]
            pos += 8
        elif wt == 5:
            val = buf[pos:pos + 4]
            pos += 4
        else:
            raise ValueError("wire type %d" % wt)
        out.append((num, wt, val))
    return out


def text(b):
    return b.decode("utf-8", "replace")


def sub(buf):
    """Decode a leaf event: strings by field number, map entries as pairs."""
    res = {}
    for num, wt, val in fields(buf):
        if wt == 2:
            try:
                inner = fields(val)
                is_map = (len(inner) in (1, 2) and
                          all(w == 2 and n in (1, 2) for n, w, _ in inner) and
                          len(val) > 2)
            except Exception:
                is_map = False
            res.setdefault(str(num), []).append(text(val))
            if is_map:
                res.setdefault(str(num) + "_map", []).append(
                    [text(v) for _, _, v in inner])
        else:
            res.setdefault(str(num), []).append(val if wt == 0 else val.hex())
    return res


def main():
    data = open(sys.argv[1], "rb").read()
    pos = 0
    while pos < len(data):
        ln, pos = varint(data, pos)
        msg = data[pos:pos + ln]
        pos += ln
        rec = {}
        for num, wt, val in fields(msg):
            if num == 1:
                rec["location"] = text(val)
            elif num == 2:
                rec["context"] = text(val)
            elif num in EVENTS and wt == 2:
                rec["event"] = EVENTS[num]
                rec["data"] = sub(val)
            else:
                rec.setdefault("other", []).append([num, wt])
        sys.stdout.write(json.dumps(rec, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
