#!/bin/sh
#
# SPIRE's guest qualification.  Run as root in a DISPOSABLE 5BSD guest: it
# installs the package, adds users and jails and changes sysctls.  With
# src's vm-provider.sh, pass it as EXTRA_SCRIPT and its inputs as EXTRA_DIR
# (README.5BSD, "Qualification").
#
# Inputs, in $D (default /root/vm-extra.d):
#   pkg-static        pkg(8), static
#   spire.pkg         the package under test
#   NAME.test         go test -c binaries: agentclient (pkg/agent/client),
#                     bsdproc, bsdharden, peertracker, unix
#   peertracker_child upstream's peertracker_test_child_posix.go, built (the
#                     guest has no Go toolchain)
#
# One line per check: PASS, FAIL or NOTE.  Exits 1 if anything failed.

D=${1:-/root/vm-extra.d}
W=$(mktemp -d /tmp/spire-guest.XXXXXX) || exit 1
chmod 0755 "$W"
npass=0 nfail=0
pass() { npass=$((npass + 1)); echo "PASS $*"; }
fail() { nfail=$((nfail + 1)); echo "FAIL $*"; }
note() { echo "NOTE $*"; }
# yes NAME cmd...: cmd succeeds.  no NAME cmd...: cmd fails.
yes() { n=$1; shift; if "$@" >"$W/out" 2>&1; then pass "$n"; else fail "$n"; sed 's/^/    /' "$W/out" | tail -15; fi; }
no() { n=$1; shift; if "$@" >"$W/out" 2>&1; then fail "$n (it succeeded)"; sed 's/^/    /' "$W/out" | tail -5; else pass "$n"; fi; }
# until SECONDS cmd...: cmd succeeds within the time.
until_ok() { t=$1; shift; while ! "$@" >"$W/until" 2>&1; do t=$((t - 1)); [ "$t" -gt 0 ] || return 1; sleep 1; done; }
as() { u=$1; shift; su -m "$u" -c "$*"; }

B=/usr/local/bin
ETC=/usr/local/etc/spire
SRV=/var/run/spire/server/private/api.sock
AGT=/var/run/spire/agent/public/api.sock

echo "== package"
uname -v
yes package-installs "$D/pkg-static" add "$D/spire.pkg"
yes user-spire id spire
yes user-spireagent id spireagent
modes() { [ "$(stat -f '%Su:%Sg %Lp' $ETC/server.conf $ETC/agent.conf | tr '\n' ,)" = 'root:spire 640,root:spireagent 640,' ]; }
yes configuration-files-private modes
no configuration-unreadable-by-others su -m nobody -c "cat $ETC/server.conf"
yes control-others-read-a-public-sample su -m nobody -c "cat $ETC/oidc-discovery-provider.conf.sample"

echo "== unit tests"
mkdir -p "$W/bin"
cat > "$W/bin/go" <<SHIM
#!/bin/sh
# peertracker's tests run "go build -o OUT SRC" for one child program.
[ "\$1" = build ] && [ "\$2" = -o ] || exit 1
exec cp "$D/peertracker_child" "\$3"
SHIM
chmod 0755 "$W/bin/go"
for t in agentclient bsdproc bsdharden peertracker unix; do
	mkdir -p "$W/$t"
	(cd "$W/$t" && PATH=$W/bin:$PATH "$D/$t.test" -test.v -test.timeout 300s) \
	    > "$W/$t.log" 2>&1
	st=$?
	p=$(grep -cE '^ *--- PASS' "$W/$t.log")
	f=$(grep -cE '^ *--- FAIL' "$W/$t.log")
	s=$(grep -cE '^ *--- SKIP' "$W/$t.log")
	if [ "$st" = 0 ] && [ "$p" -gt 0 ] && [ "$f" = 0 ]; then
		pass "unit-$t ($p passed, $s skipped)"
	else
		fail "unit-$t (exit $st: $p passed, $f failed, $s skipped)"
		grep -vE '^ *(=== |--- PASS)' "$W/$t.log" | tail -40 | sed 's/^/    /'
	fi
	grep -E '^ *--- SKIP' "$W/$t.log" | sed 's/^/NOTE /'
done
# The states test must have run: a skip would hide a kernel without them.
yes states-test-ran grep -qE '^--- PASS: TestDescriptorStatesLocked' "$W/peertracker.log"

echo "== server"
yes server-starts service spire_server onestart
if until_ok 60 $B/spire-server healthcheck -socketPath $SRV; then
	pass server-healthy
else
	fail server-healthy; tail -30 /var/log/messages | sed 's/^/    /'
fi
$B/spire-server bundle show -socketPath $SRV > $ETC/bootstrap.crt
TOKEN=$($B/spire-server token generate -socketPath $SRV \
    -spiffeID spiffe://example.org/node | awk '/^Token:/ {print $2}')
[ -n "$TOKEN" ] && pass join-token || fail join-token

echo "== agent"
pw useradd wl1 -u 2001 -d /nonexistent -s /bin/sh
pw useradd wl2 -u 2002 -d /nonexistent -s /bin/sh
SHA=$(sha256 -q $B/spire-agent)
yes entry-uid $B/spire-server entry create -socketPath $SRV \
    -parentID spiffe://example.org/node -spiffeID spiffe://example.org/wl1 \
    -selector unix:uid:2001
yes entry-uid-path-sha256 $B/spire-server entry create -socketPath $SRV \
    -parentID spiffe://example.org/node -spiffeID spiffe://example.org/wl1-bin \
    -selector unix:uid:2001 -selector unix:path:$B/spire-agent \
    -selector unix:sha256:$SHA
sed -e '/WorkloadAttestor "unix"/,/^    }/ s/plugin_data {/plugin_data {\
            discover_workload_path = true/' $ETC/agent.conf.sample > $ETC/agent.conf
# Review 1 L8: an agent user with the server's uid under another name.
pw useradd spirealias -o -u "$(id -u spire)" -g spire -d /nonexistent -s /usr/sbin/nologin
sysrc -q spire_agent_user=spirealias >/dev/null
no agent-refuses-server-uid service spire_agent onestart
sysrc -qx spire_agent_user >/dev/null
sysrc -q spire_agent_flags="-joinToken $TOKEN" >/dev/null
yes agent-starts service spire_agent onestart
if until_ok 60 $B/spire-agent healthcheck -socketPath $AGT; then
	pass agent-healthy
else
	fail agent-healthy; tail -30 /var/log/messages | sed 's/^/    /'
fi
APID=$(cat /var/run/spire/spire_agent.child.pid 2>/dev/null)
if [ -z "$APID" ] || ! kill -0 "$APID"; then
	# Every check below needs a live agent: a refusal proves nothing without one.
	fail agent-is-alive; echo "SPIRE_GUEST pass=$npass fail=$nfail (stopped early)"; exit 1
fi
[ "$(ps -o user= -p "$APID" | tr -d ' ')" = spireagent ] &&
    pass agent-runs-as-spireagent || fail agent-runs-as-spireagent

echo "== attestation"
fetch() { as "$1" "$B/spire-agent api fetch x509 -socketPath $AGT -timeout 10s"; }
got() { fetch "$1" 2>&1 | grep -q "$2"; }
until_ok 30 got wl1 spiffe://example.org/wl1 && pass svid-by-uid || fail svid-by-uid
got wl1 spiffe://example.org/wl1-bin && pass svid-by-path-and-sha256 || fail svid-by-path-and-sha256
no svid-refused-other-uid fetch wl2
# A caller in another jail is refused by default (jailed_callers).
no svid-refused-jailed jail -c path=/ command=/usr/bin/su -m wl1 -c \
    "$B/spire-agent api fetch x509 -socketPath $AGT -timeout 10s"
grep -h "caller runs in jail" /var/log/messages | tail -1 | grep -q . &&
    pass jailed-refusal-logged || fail jailed-refusal-logged

echo "== protection"
# Control: the same tools, as the same user, on a process that is not protected.
su -m spireagent -c "/bin/sleep 600" & sleep 1
CPID=$(pgrep -u spireagent -x sleep | head -1)
yes control-ktrace as spireagent "ktrace -f /tmp/kt.$$ -p $CPID"
yes control-procstat-e as spireagent "procstat -h -e $CPID | grep ="
yes control-procstat-k as spireagent "procstat -h -k $CPID | grep ."
kill "$CPID"
yes agent-truss-refused as spireagent "timeout 5 truss -o /dev/null -p $APID 2>&1 | grep -iE \"not permitted|denied\""
no agent-ktrace-refused as spireagent "ktrace -f /tmp/kt.$$ -p $APID"
no agent-procstat-e-refused as spireagent "procstat -h -e $APID | grep ="
no agent-procstat-k-refused as spireagent "procstat -h -k $APID | grep ."
yes agent-visible-to-root sh -c "procstat -h -e $APID | grep ="
procstat -f -C "$APID" > "$W/fds"
grep -F "$AGT" "$W/fds" | sed 's/^/NOTE listener: /'

SOCK=$(grep -F "$AGT" "$W/fds")
[ -n "$SOCK" ] && pass listener-found || fail listener-found
echo "== see_other_uids=0"
sysctl security.bsd.see_other_uids=0 >/dev/null
# Without audit_log_enabled the server does not track its callers.
yes root-cli-works-without-audit $B/spire-server entry show -socketPath $SRV
yes spire-cli-works su -m spire -c "$B/spire-server entry show -socketPath $SRV"
no svid-fails-closed fetch wl1
sysctl security.bsd.see_other_uids=1 >/dev/null
until_ok 10 got wl1 spiffe://example.org/wl1 && pass svid-returns || fail svid-returns

echo "== restart"
kill -9 "$APID"
newpid() { p=$(cat /var/run/spire/spire_agent.child.pid) && [ "$p" != "$APID" ] && kill -0 "$p"; }
if until_ok 30 newpid && until_ok 60 got wl1 spiffe://example.org/wl1; then
	pass agent-restarted-and-serving
else
	fail agent-restarted-and-serving; tail -20 /var/log/messages | sed 's/^/    /'
fi
yes agent-stops service spire_agent onestop

echo "== server with audit_log_enabled"
yes server-stops-for-audit service spire_server onestop
sed "s/^server {/server {\\
    audit_log_enabled = true/" $ETC/server.conf.sample > $ETC/server.conf
yes server-starts-audit service spire_server onestart
until_ok 60 $B/spire-server healthcheck -socketPath $SRV && pass server-healthy-audit || fail server-healthy-audit
yes root-cli-works-audit $B/spire-server entry show -socketPath $SRV
sysctl security.bsd.see_other_uids=0 >/dev/null
no root-cli-refused-audit $B/spire-server entry show -socketPath $SRV
yes spire-cli-works-audit su -m spire -c "$B/spire-server entry show -socketPath $SRV"
sysctl security.bsd.see_other_uids=1 >/dev/null
yes server-stops service spire_server onestop
no nothing-left pgrep -x 'spire-agent|spire-server'

cp "$W"/*.log /root/ 2>/dev/null
rm -rf "$W"
echo "SPIRE_GUEST pass=$npass fail=$nfail"
[ "$nfail" = 0 ]
