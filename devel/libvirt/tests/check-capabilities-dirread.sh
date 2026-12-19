#!/bin/sh
# Inject a mid-stream virDirRead error in an isolated bhyve daemon.
set -eu
if [ "$#" -ne 1 ]; then echo "usage: $0 /path/to/libvirt-build" >&2; exit 2; fi
build=$1
scriptdir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
run=$(mktemp -d "${TMPDIR:-/tmp}/libvirt-bhyve-read.XXXXXXXX")
pid=
cleanup() {
    if [ -n "$pid" ]; then kill "$pid" 2>/dev/null || :; wait "$pid" 2>/dev/null || :; fi
    if [ "${KEEP_TEST_ARTIFACTS:-0}" = 1 ]; then printf 'Logs: %s\n' "$run"; else rm -rf "$run"; fi
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir -p "$run/config/libvirt" "$run/cache" "$run/runtime" "$run/firmware"
chmod 700 "$run/runtime"
export XDG_CONFIG_HOME="$run/config" XDG_CACHE_HOME="$run/cache" XDG_RUNTIME_DIR="$run/runtime" LIBVIRT_AUTOSTART=0
printf 'firmware_dir = "%s"\n' "$run/firmware" > "$run/config/libvirt/bhyve.conf"
: > "$run/firmware/CUSTOM.fd"
"${CC:-cc}" -shared -fPIC -Wall -Wextra -Werror -o "$run/fault.so" "$scriptdir/fault-dirread.c"
env LD_PRELOAD="$run/fault.so" FW_TEST_DIR="$run/firmware" FW_TEST_MARKER="$run/injected" \
    "$build/src/virtbhyved" --timeout 60 --pid-file "$run/daemon.pid" >"$run/daemon.log" 2>&1 &
pid=$!
i=0
while [ ! -S "$run/runtime/libvirt/virtbhyved-sock" ]; do
    kill -0 "$pid" 2>/dev/null || { echo 'daemon exited' >&2; exit 1; }
    i=$((i + 1)); [ "$i" -lt 30 ] || { echo 'socket timeout' >&2; exit 1; }
    sleep 1
done
if "$build/tools/virsh" -c bhyve:///session domcapabilities --virttype bhyve >"$run/output" 2>"$run/error"; then
    echo 'unexpected success after mid-stream directory error' >&2
    exit 1
fi
if [ ! -f "$run/injected" ]; then echo 'fault was not injected' >&2; exit 1; fi
printf 'mid-stream capabilities directory read error rejected\n'
