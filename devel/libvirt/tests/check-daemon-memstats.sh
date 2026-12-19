#!/bin/sh
# Exercise public virNodeGetMemoryStats through an isolated bhyve session.
set -eu
if [ "$#" -ne 1 ]; then
    echo "usage: $0 /path/to/libvirt-build" >&2
    exit 2
fi
build_dir=$1
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/libvirt-bhyve-memstats.XXXXXXXX")
mkdir -p "$run_dir/config" "$run_dir/cache" "$run_dir/runtime"
chmod 700 "$run_dir/runtime"
export XDG_CONFIG_HOME="$run_dir/config"
export XDG_CACHE_HOME="$run_dir/cache"
export XDG_RUNTIME_DIR="$run_dir/runtime"
export LIBVIRT_AUTOSTART=0
daemon_pid=
cleanup() {
    if [ -n "$daemon_pid" ]; then
        kill "$daemon_pid" 2>/dev/null || :
        wait "$daemon_pid" 2>/dev/null || :
    fi
    printf 'Logs and temporary runtime: %s\n' "$run_dir"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
"$build_dir/src/virtbhyved" --timeout 60 --pid-file "$run_dir/daemon.pid" \
    --verbose >"$run_dir/daemon.log" 2>&1 &
daemon_pid=$!
i=0
while [ ! -S "$XDG_RUNTIME_DIR/libvirt/virtbhyved-sock" ]; do
    if ! kill -0 "$daemon_pid" 2>/dev/null; then
        echo 'virtbhyved exited before creating its socket' >&2
        exit 1
    fi
    i=$((i + 1))
    if [ "$i" -ge 30 ]; then
        echo 'timed out waiting for virtbhyved socket' >&2
        exit 1
    fi
    sleep 1
done
"$build_dir/tools/virsh" -c bhyve:///session nodememstats >"$run_dir/memstats.log"
cat "$run_dir/memstats.log"
for field in total free cached buffers; do
    if ! grep -Eq "^${field}[[:space:]]*:[[:space:]]*[0-9]+ KiB" "$run_dir/memstats.log"; then
        echo "missing memory field: $field" >&2
        exit 1
    fi
done
