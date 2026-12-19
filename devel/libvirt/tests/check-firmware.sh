#!/bin/sh
# Live libvirt XML-to-argv regression; never starts a guest or installs a service.
set -eu
if [ "$#" -ne 1 ]; then
    echo "usage: $0 /path/to/libvirt-build" >&2
    exit 2
fi
build=$1
run=$(mktemp -d "${TMPDIR:-/tmp}/libvirt-bhyve-fw.XXXXXXXX")
mkdir -p "$run/config/libvirt" "$run/cache" "$run/runtime" "$run/firmware"
chmod 700 "$run/runtime"
export XDG_CONFIG_HOME="$run/config" XDG_CACHE_HOME="$run/cache" XDG_RUNTIME_DIR="$run/runtime" LIBVIRT_AUTOSTART=0
printf 'firmware_dir = "%s"\n' "$run/firmware" > "$run/config/libvirt/bhyve.conf"
: > "$run/disk.raw"
cat > "$run/domain.xml" <<XML
<domain type='bhyve'><name>firmware-regression</name>
<uuid>ca1b61f9-c521-4aa4-84b0-7a441157258d</uuid><memory unit='MiB'>256</memory><vcpu>1</vcpu>
<os firmware='efi'><type arch='x86_64'>hvm</type></os>
<devices><disk type='file' device='disk'><driver type='raw'/><source file='$run/disk.raw'/><target dev='vda' bus='virtio'/></disk></devices></domain>
XML
pid=
cleanup() {
    chmod 700 "$run/firmware" 2>/dev/null || :
    if [ -n "$pid" ]; then kill "$pid" 2>/dev/null || :; wait "$pid" 2>/dev/null || :; fi
    if [ "${KEEP_TEST_ARTIFACTS:-0}" = 1 ]; then
        printf 'Logs and fixtures: %s\n' "$run"
    else
        rm -rf "$run"
    fi
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
"$build/src/virtbhyved" --timeout 60 --pid-file "$run/daemon.pid" >"$run/daemon.log" 2>&1 &
pid=$!
i=0
while [ ! -S "$run/runtime/libvirt/virtbhyved-sock" ]; do
    kill -0 "$pid" 2>/dev/null || { echo 'daemon exited' >&2; exit 1; }
    i=$((i + 1)); [ "$i" -lt 30 ] || { echo 'socket timeout' >&2; exit 1; }
    sleep 1
done
convert() { "$build/tools/virsh" -c bhyve:///session domxml-to-native bhyve-argv "$run/domain.xml" >"$run/output" 2>"$run/error"; }
expect_failure() { if convert; then echo "unexpected success: $1" >&2; exit 1; fi; }
expect_loader() { convert; if ! grep -Fq "bootrom,$run/firmware/$1," "$run/output"; then echo "wrong loader: $1" >&2; cat "$run/output" >&2; exit 1; fi; }
expect_failure empty
mv "$run/firmware" "$run/firmware.absent"
expect_failure missing_directory
mv "$run/firmware.absent" "$run/firmware"
: > "$run/firmware/BHYVE_UEFI_VARS.fd"
expect_failure vars_only
: > "$run/firmware/CUSTOM.fd"
expect_loader CUSTOM.fd
: > "$run/firmware/BHYVE_UEFI.fd"
expect_loader BHYVE_UEFI.fd
rm "$run/firmware/CUSTOM.fd" "$run/firmware/BHYVE_UEFI_VARS.fd"
expect_loader BHYVE_UEFI.fd
: > "$run/firmware/BHYVE_UEFI_VARS.fd"
expect_loader BHYVE_UEFI.fd
mv "$run/firmware/BHYVE_UEFI.fd" "$run/real-code.fd"
ln -s "$run/real-code.fd" "$run/firmware/BHYVE_UEFI.fd"
expect_loader BHYVE_UEFI.fd
chmod 000 "$run/firmware"
expect_failure unreadable
if ! grep -q 'Permission denied' "$run/error"; then echo 'missing directory error detail' >&2; cat "$run/error" >&2; exit 1; fi
printf 'firmware fallback, priority, template-only and directory errors passed\n'
