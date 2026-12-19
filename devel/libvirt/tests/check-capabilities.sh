#!/bin/sh
set -eu
[ "$#" -eq 1 ] || { echo "usage: $0 /path/to/libvirt-build" >&2; exit 2; }
build=$1
run=$(mktemp -d "${TMPDIR:-/tmp}/libvirt-bhyve-caps.XXXXXXXX")
pid=
cleanup() {
 chmod 700 "$run/firmware" 2>/dev/null || :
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
"$build/src/virtbhyved" --timeout 60 --pid-file "$run/daemon.pid" >"$run/daemon.log" 2>&1 &
pid=$!
i=0
while [ ! -S "$run/runtime/libvirt/virtbhyved-sock" ]; do
 kill -0 "$pid" 2>/dev/null || { echo 'daemon exited' >&2; exit 1; }
 i=$((i+1)); [ "$i" -lt 30 ] || exit 1
 sleep 1
done
caps() { "$build/tools/virsh" -c bhyve:///session domcapabilities --virttype bhyve >"$run/output" 2>"$run/error"; }
check_absent() { if grep -Fq "$run/firmware/$1" "$run/output"; then echo "unexpected $1" >&2; exit 1; fi; }
check_present() { if ! grep -Fq "$run/firmware/$1" "$run/output"; then echo "missing $1" >&2; cat "$run/output" >&2; exit 1; fi; }
caps
mv "$run/firmware" "$run/absent"
caps
mv "$run/absent" "$run/firmware"
: > "$run/firmware/BHYVE_UEFI_VARS.fd"
caps
check_absent BHYVE_UEFI_VARS.fd
: > "$run/firmware/BHYVE_UEFI.fd"
: > "$run/firmware/CUSTOM.fd"
: > "$run/firmware/.hidden"
: > "$run/code"
ln -s "$run/code" "$run/firmware/SYMLINK.fd"
caps
check_present BHYVE_UEFI.fd
check_present CUSTOM.fd
check_present SYMLINK.fd
check_absent BHYVE_UEFI_VARS.fd
check_absent .hidden
chmod 000 "$run/firmware"
if caps; then echo 'unexpected success on unreadable directory' >&2; exit 1; fi
grep -q 'Permission denied' "$run/error" || { cat "$run/error" >&2; exit 1; }
printf 'domain capability loader filtering, custom loaders and open errors passed\n'
