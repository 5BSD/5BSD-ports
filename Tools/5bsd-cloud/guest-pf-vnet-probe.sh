#!/bin/sh
# Only isolated probe jails in the disposable worker are changed.
set -eu
[ "$(uname -s)" = FreeBSD ] && [ "$(id -u)" = 0 ] || exit 64
[ -f /tests/5bsd-cloud-disposable ] || exit 64
[ "$#" -eq 1 ] || exit 64
work=$1
[ "$work" = /tmp/5bsd-pf-vnet-probe-r1 ] || exit 64
vnet=cloud-pf-probe-r1
shared=cloud-pf-shared-r1
jls -j "$vnet" >/dev/null 2>&1 && exit 65
jls -j "$shared" >/dev/null 2>&1 && exit 65
made_vnet=no
made_shared=no
cleanup()
{
 rc=$?
 trap - EXIT HUP INT TERM
 [ "$made_shared" = no ] || jail -r "$shared" || rc=1
 [ "$made_vnet" = no ] || jail -r "$vnet" || rc=1
 pfctl -sr > "$work/host-rules-after" || rc=1
 cmp -s "$work/host-rules-before" "$work/host-rules-after" || rc=1
 jls -j "$vnet" >/dev/null 2>&1 && rc=1
 jls -j "$shared" >/dev/null 2>&1 && rc=1
 [ "$rc" -ne 0 ] || printf 'PF_VNET_PROBE_PASS_WITH_CLEANUP\n'
 exit "$rc"
}
pfctl -sr > "$work/host-rules-before"
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
jail -c name="$vnet" path=/ vnet persist
made_vnet=yes
jail -c name="$shared" path=/ ip4=inherit ip6=inherit persist
made_shared=yes
"$work/pf-vnet-status" "$vnet" vnet > "$work/disabled"
cat "$work/disabled"
grep -qx BOUND_PF_RUNNING=0 "$work/disabled"
jexec "$vnet" pfctl -e
"$work/pf-vnet-status" "$vnet" vnet > "$work/enabled"
cat "$work/enabled"
grep -qx BOUND_PF_RUNNING=1 "$work/enabled"
"$work/pf-vnet-status" "$shared" shared
