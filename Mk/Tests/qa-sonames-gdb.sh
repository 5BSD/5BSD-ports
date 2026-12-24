#!/bin/sh
# Exercise the ports SONAME check on a GDB Python helper and an ELF library.
set -eu
scripts=$(CDPATH= cd -- "$(dirname "$0")/../Scripts" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/qa-sonames.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
mkdir -p "$tmp/stage/usr/local/lib"
lib="$tmp/stage/usr/local/lib"
printf 'int qa_probe(void) { return 0; }\n' | "${CC:-cc}" -shared -fPIC -x c - -o "$lib/libqa.so.1"
printf '#!/usr/bin/env python3\nprint("debug")\n' > "$lib/libpython.so.1-gdb.py"
{
    printf '%s\n' '#!/bin/sh' 'warn() { printf "Warning: %s\n" "$*" >&2; }'
    sed -n '/^sonames() {/,/^}/p' "$scripts/qa.sh"
    printf '%s\n' 'sonames'
} > "$tmp/run.sh"
STAGEDIR="$tmp/stage" PREFIX=/usr/local sh "$tmp/run.sh" > "$tmp/output" 2>&1
grep -q 'libqa.so.1.*SONAME' "$tmp/output"
if grep -q 'gdb.py' "$tmp/output"; then cat "$tmp/output" >&2; exit 1; fi
# Even a misleading -gdb.py suffix must not suppress warnings for an ELF file.
cp "$lib/libqa.so.1" "$lib/libelf.so.1-gdb.py"
STAGEDIR="$tmp/stage" PREFIX=/usr/local sh "$tmp/run.sh" > "$tmp/output" 2>&1
grep -q 'libelf.so.1-gdb.py.*SONAME' "$tmp/output"
printf '%s\n' 'SONAME QA GDB-helper test: PASS'
