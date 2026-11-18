#!/bin/sh
# PF qualification on a fresh disposable guest, before installing workloads.
# Successful execution is not acceptance: inspect all seven JUnit outcomes.
set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
[ $# = 1 ] || { echo 'usage: guest-pf-local-qualification.sh expected-kernel-sha256' >&2; exit 64; }
case "$1" in *[!0-9a-f]*|'') exit 64;; esac
[ ${#1} = 64 ] || exit 64
[ "$(id -u)" = 0 ]
[ -f /tests/5bsd-cloud-disposable ]
enforcement=$(sysctl -n kern.mac_capability_isolation.enforce)
[ "$enforcement" = 1 ]
setting=$(sysctl -n net.pf.filter_local)
[ "$setting" = 0 ]
bootfile=$(sysctl -n kern.bootfile)
[ "$bootfile" = /boot/kernel/kernel ]
actual=$(sha256 -q "$bootfile")
[ "$actual" = "$1" ]
for process in kubelet kube-proxy crio critest; do
 status=0; pgrep -x "$process" >/dev/null || status=$?
 [ "$status" = 1 ]
done
jails=$(jls -h jid)
[ "$jails" = jid ]
pfinfo=$(pfctl -si)
printf '%s\n' "$pfinfo" | grep -q '^Status: Disabled'
for selector in rules states Anchors; do
 content=$(pfctl -s "$selector")
 [ -z "$content" ]
done
w=/tmp/5bsd-pf-local-qualification
mkdir -m 700 "$w"
cd "$w"
uname -a > uname.txt
sysctl kern.version kern.bootfile kern.mac_capability_isolation.enforce net.pf.filter_local > kernel.txt
printf '%s\n' "$actual" > kernel.sha256
pfctl -sr > rules.before
pfctl -ss > states.before
pfctl -s Anchors > anchors.before
jls -h jid > jails.before
ifconfig -l > interfaces.before
suite=/usr/tests/sys/netpfil/pf/openbsd/Kyuafile
sha256 -q /usr/tests/sys/netpfil/pf/openbsd/local_delivery_test > local-test.sha256
sha256 -q /usr/tests/sys/netpfil/pf/openbsd/vnet_test > vnet-test.sha256
status=0
kyua test --results-file="$w/results.db" --kyuafile="$suite" \
 local_delivery_test:ipv4 local_delivery_test:ipv6 \
 vnet_test:isolation vnet_test:limits vnet_test:clones \
 vnet_test:teardown_live_states vnet_test:nested > test.log 2>&1 || status=$?
printf '%s\n' "$status" > test-exit-status
kyua report-junit --results-file="$w/results.db" > results.xml
pfctl -sr > rules.after
pfctl -ss > states.after
pfctl -s Anchors > anchors.after
jls -h jid > jails.after
ifconfig -l > interfaces.after
cmp rules.before rules.after
cmp states.before states.after
cmp anchors.before anchors.after
cmp jails.before jails.after
cmp interfaces.before interfaces.after
setting=$(sysctl -n net.pf.filter_local)
[ "$setting" = 0 ]
pfinfo=$(pfctl -si)
printf '%s\n' "$pfinfo" | grep -q '^Status: Disabled'
printf '%s\n' "$status" > runner-exit-status
printf 'RUN_FINISHED: inspect %s/results.xml for all seven passing cases\n' "$w"
exit "$status"
