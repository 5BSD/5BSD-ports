#!/bin/sh
# Exercise the FreeBSD helper from an already patched libvirt source tree.
set -eu
if [ "$#" -ne 1 ]; then
    echo "usage: $0 /path/to/libvirt-source" >&2
    exit 2
fi
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
source_file=$1/src/util/virhostmem.c
: "${PYTHON:=python3}"
: "${CC:=cc}"
test_dir=$(mktemp -d "${TMPDIR:-/tmp}/libvirt-memstats.XXXXXXXX")
trap 'rm -rf "$test_dir"' EXIT HUP INT TERM
"$PYTHON" "$script_dir/generate_memstats_test.py" "$source_file" "$test_dir/test.c"
"$CC" -Wall -Wextra -Werror -o "$test_dir/test" "$test_dir/test.c"
"$test_dir/test"
