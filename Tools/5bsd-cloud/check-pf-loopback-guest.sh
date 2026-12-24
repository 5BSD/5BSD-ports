#!/bin/sh
# Disposable matching worker only: actual loopback PF packet checks.
set -eu
case "${1:-}" in
 4) family=4; af=inet; address=127.0.0.1; port=33282; redirect=33281 ;;
 6) family=6; af=inet6; address=::1; port=33382; redirect=33381 ;;
 *) echo 'usage: sh check-pf-loopback-guest.sh 4|6' >&2; exit 64 ;;
esac
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
test -f /tests/5bsd-cloud-disposable
test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1
probe=0; pgrep -x critest >/dev/null || probe=$?; test "$probe" = 1
test -z "$(crictl --runtime-endpoint unix:///var/run/crio/crio.sock --timeout 120s pods -q)"
test "$(pfctl -s info | awk '/^Status:/ {print $2}')" = Enabled
w=/tmp/5bsd-pf-local-proof-v$family
mkdir -m 700 "$w"
anchor=cni-rdr/5bsd-local-proof-v$family
label=5bsd-local-proof-v$family
if pfctl -a "$anchor" -sr > "$w/anchor-before" 2> "$w/anchor-before.err"; then
 test ! -s "$w/anchor-before"
else
 grep -qx 'pfctl: Anchor does not exist' "$w/anchor-before.err"
fi
pfctl -sr > "$w/root-before"
sockstat -"$family" -l -P tcp -p $redirect,$port > "$w/listeners-before"
test "$(wc -l < "$w/listeners-before" | tr -d ' ')" = 1
server=
installed=0
cleanup() {
 status=$?
 trap - EXIT HUP INT TERM
 if test -n "$server"; then kill "$server" 2>/dev/null || :; wait "$server" 2>/dev/null || :; fi
 if test "$installed" = 1; then
  pfctl -k label -k "$label" > "$w/cleanup-states" 2>&1 || status=1
  pfctl -a "$anchor" -F rules > "$w/cleanup-rules" 2>&1 || status=1
 fi
 pfctl -sr > "$w/root-after" || status=1
 cmp "$w/root-before" "$w/root-after" || status=1
 printf '%s\n' "$status" > "$w/exit-status"
 exit "$status"
}
trap cleanup EXIT HUP INT TERM
printf "5bsd-local-proof-v%s\n" "$family" > "$w/response"
start_server() {
 nc -"$family" -l -N $address $port < "$w/response" > "$w/server-input" 2> "$w/server.err" &
 server=$!
 i=0
 while ! sockstat -"$family" -l -P tcp -p $port | awk -v pid="$server" '$3 == pid { found=1 } END { exit !found }' ; do
  kill -0 "$server"
  i=$((i+1)); test "$i" -lt 100
  sleep 0.2
 done
}
start_server
nc -"$family" -N -w 10 $address $port < /dev/null > "$w/direct-response"
wait "$server"; server=
cmp "$w/response" "$w/direct-response"
printf 'DIRECT_PASS\n'
printf 'pass out quick on lo0 %s proto tcp from %s to %s port %s rdr-to %s port %s label "%s"\n' "$af" "$address" "$address" "$redirect" "$address" "$port" "$label" > "$w/redirect.rules"
pfctl -n -a "$anchor" -f "$w/redirect.rules"
installed=1
pfctl -a "$anchor" -f "$w/redirect.rules"
start_server
nc -"$family" -N -w 10 $address $redirect < /dev/null > "$w/redirect-response"
wait "$server"; server=
cmp "$w/response" "$w/redirect-response"
printf 'REDIRECT_PASS\n'
pfctl -a "$anchor" -vvsr > "$w/redirect-counters"
pfctl -k label -k "$label"
printf 'block return out quick on lo0 %s proto tcp from %s to %s port %s label "%s"\n' "$af" "$address" "$address" "$port" "$label" > "$w/block.rules"
pfctl -a "$anchor" -f "$w/block.rules"
start_server
if nc -"$family" -z -w 5 $address $port > "$w/blocked.out" 2> "$w/blocked.err"; then
 echo 'BLOCK_FAILED'; exit 1
fi
kill -0 "$server"
pfctl -a "$anchor" -vvsr > "$w/block-counters"
printf 'BLOCK_PASS\n'
