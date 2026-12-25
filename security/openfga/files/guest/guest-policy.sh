#!/bin/sh
# OPA and OpenFGA in a disposable guest: install, start, decide, restart.
# Inputs in $D: pkg-static, opa.pkg, openfga.pkg
D=${1:-/root/vm-extra.d}; W=$(mktemp -d /tmp/policy.XXXXXX); chmod 755 $W
npass=0 nfail=0
pass() { npass=$((npass+1)); echo "PASS $*"; }
fail() { nfail=$((nfail+1)); echo "FAIL $*"; }
yes() { n=$1; shift; if "$@" >$W/out 2>&1; then pass "$n"; else fail "$n"; tail -15 $W/out | sed 's/^/    /'; fi; }
no() { n=$1; shift; if "$@" >$W/out 2>&1; then fail "$n (it succeeded)"; tail -5 $W/out | sed 's/^/    /'; else pass "$n"; fi; }
until_ok() { t=$1; shift; while ! "$@" >$W/u 2>&1; do t=$((t-1)); [ $t -gt 0 ] || return 1; sleep 1; done; }
# post URL JSON: the body of the answer (fetch(1) cannot POST).
post() { h=${1#http://}; p=/${h#*/}; h=${h%%/*}
	printf 'POST %s HTTP/1.1\r\nHost: %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' \
	    "$p" "$h" "${#2}" "$2" | nc -w 10 "${h%:*}" "${h#*:}"; }
says() { r=$1; shift; "$@" | tee $W/last | grep -qE "$r"; }
owner() { ps -axo user,command | awk -v c="$1" 'index($0, c) && !/daemon/ && !/awk/ {print $1; exit}'; }
only_loopback() { l=$(sockstat -46l -q | awk -v c="$1" '$2 == c {print $6}'); [ -n "$l" ] && ! echo "$l" | grep -v '^127\.0\.0\.1:'; }

# back NAME COMMAND CHECK...: kill the server; daemon(8) must bring another one that passes CHECK.
back() { n=$1 c=$2; shift 2; p=$(pgrep -f "^$c" | head -1); [ -n "$p" ] && kill -9 $p; until_ok 30 "$@" && q=$(pgrep -f "^$c" | head -1) && [ -n "$p" ] && [ -n "$q" ] && [ "$p" != "$q" ] && pass "$n" || fail "$n ($p -> $q)"; }
# After "service stop", no longer than the restart delay may bring it back.
stays_gone() { sleep 7; ! pgrep -f "^$1" >/dev/null; }

echo "== OPA"
yes opa-installs $D/pkg-static add $D/opa.pkg
cat > /usr/local/etc/opa/policies/agent.rego <<'R'
package agent
default allow := false
allow if { input.agent == "spiffe://example.org/wl1"; input.action == "read" }
R
# A configuration that is named but missing, or not readable for the service, stops the start.
sysrc -q opa_config=/usr/local/etc/opa/no.yaml >/dev/null
no opa-missing-config-refused service opa onestart
echo 'decision_logs: {console: true}' > /usr/local/etc/opa/no.yaml; chmod 600 /usr/local/etc/opa/no.yaml
no opa-unreadable-config-refused service opa onestart
no opa-refusals-start-nothing pgrep -x opa
chgrp opa /usr/local/etc/opa/no.yaml; chmod 640 /usr/local/etc/opa/no.yaml
yes opa-readable-config-starts service opa onestart
yes opa-config-reaches-opa sh -c 'sleep 1; ps -axww -o command | grep "opa run" | grep -v grep | grep -q -- "--config-file /usr/local/etc/opa/no.yaml"'
service opa onestop >/dev/null 2>&1; sysrc -qx opa_config; rm /usr/local/etc/opa/no.yaml
yes opa-starts service opa onestart
until_ok 30 fetch -qo - http://127.0.0.1:8181/health && pass opa-healthy || fail opa-healthy
q=http://127.0.0.1:8181/v1/data/agent/allow
yes opa-allows says '"result":true' post $q '{"input":{"agent":"spiffe://example.org/wl1","action":"read"}}'
yes opa-denies-action says '"result":false' post $q '{"input":{"agent":"spiffe://example.org/wl1","action":"write"}}'
yes opa-denies-agent says '"result":false' post $q '{"input":{"agent":"spiffe://example.org/other","action":"read"}}'
[ "$(owner '/usr/local/bin/opa run')" = opa ] && pass opa-account || fail "opa-account ($(owner '/usr/local/bin/opa run'))"
yes opa-loopback-only only_loopback opa
back opa-killed-comes-back '/usr/local/bin/opa run' fetch -qo - http://127.0.0.1:8181/health
yes opa-stops service opa onestop
yes opa-stays-stopped stays_gone '/usr/local/bin/opa run'
sysrc -q opa_flags="--log-level=debug" >/dev/null
yes opa-starts-with-flags service opa onestart
yes opa-flags-reach-opa sh -c 'sleep 1; ps -axo command | grep "opa run" | grep -v grep | grep -q -- --log-level=debug'
service opa onestop >/dev/null 2>&1

echo "== OpenFGA"
yes fga-installs $D/pkg-static add $D/openfga.pkg
yes fga-version sh -c 'openfga version 2>&1 | grep -F v1.'
yes fga-starts service openfga onestart
F=http://127.0.0.1:8090
fgaup() { fetch -qo - $F/healthz | grep -q SERVING; }
until_ok 30 fgaup && pass fga-healthy || { fail fga-healthy; tail -15 /var/log/messages | sed 's/^/    /'; }
post $F/stores '{"name":"guest-test"}' > $W/s; SID=$(sed -n 's/.*"id":"\([A-Z0-9]*\)".*/\1/p' $W/s | head -1)
[ -n "$SID" ] && pass fga-store || { fail fga-store; sed 's/^/    /' $W/s; }
M='{"schema_version":"1.1","type_definitions":[{"type":"user"},{"type":"agent","relations":{"acts_for":{"this":{}}},"metadata":{"relations":{"acts_for":{"directly_related_user_types":[{"type":"user"}]}}}},{"type":"document","relations":{"reader":{"this":{}}},"metadata":{"relations":{"reader":{"directly_related_user_types":[{"type":"user"},{"type":"agent"}]}}}}]}'
yes fga-model says authorization_model_id post $F/stores/$SID/authorization-models "$M"
post $F/stores/$SID/write '{"writes":{"tuple_keys":[{"user":"agent:wl1","relation":"reader","object":"document:plan"}]}}' >/dev/null
chk() { post $F/stores/$SID/check "{\"tuple_key\":{\"user\":\"agent:$1\",\"relation\":\"reader\",\"object\":\"document:plan\"}}"; }
yes fga-allows says '"allowed":true' chk wl1
yes fga-denies says '"allowed":false' chk wl2
[ "$(owner '/usr/local/bin/openfga run')" = openfga ] && pass fga-account || fail "fga-account ($(owner '/usr/local/bin/openfga run'))"
yes fga-loopback-only only_loopback openfga
[ "$(stat -f '%Su %Lp' /var/db/openfga)" = "openfga 700" ] && pass fga-data-private || fail fga-data-private
[ "$(stat -f '%Sg %Lp' /usr/local/etc/openfga/config.yaml)" = "openfga 640" ] && pass fga-config-private || fail "fga-config-private ($(stat -f '%Sg %Lp' /usr/local/etc/openfga/config.yaml))"
yes fga-restarts service openfga onerestart
until_ok 30 fgaup || fail fga-healthy-after-restart
yes fga-data-survives says '"allowed":true' chk wl1
back fga-killed-comes-back '/usr/local/bin/openfga run' fgaup
yes fga-stops service openfga onestop
yes fga-stays-stopped stays_gone '/usr/local/bin/openfga run'
no nothing-left pgrep -x 'opa|openfga'
echo "POLICY_GUEST pass=$npass fail=$nfail"; [ $nfail = 0 ]
