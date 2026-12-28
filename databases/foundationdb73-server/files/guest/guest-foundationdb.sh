#!/bin/sh
# FoundationDB in a disposable guest: one server, then the same with TLS, then three processes.
# $D: pkg-static, libeio.pkg, libfmt.pkg, foundationdb73-client.pkg, foundationdb73-server.pkg, fdbtest.py
# The guest needs python3.12 with ctypes, 4 GB of memory and 4 GB free in /var.
D=${1:-/root/vm-extra.d}; W=$(mktemp -d /tmp/fdb.XXXXXX); chmod 755 $W
npass=0 nfail=0
pass() { npass=$((npass+1)); echo "PASS $*"; }
fail() { nfail=$((nfail+1)); echo "FAIL $*"; }
yes() { n=$1; shift; if "$@" >$W/out 2>&1; then pass "$n"; tail -2 $W/out | cut -c1-200 | sed 's/^/    /'; return 0; fi; fail "$n"; tail -15 $W/out | cut -c1-400 | sed 's/^/    /'; return 1; }
no() { n=$1; shift; if "$@" >$W/out 2>&1; then fail "$n (it succeeded)"; tail -5 $W/out | sed 's/^/    /'; else pass "$n"; fi; }
until_ok() { local t=$1; shift; while ! "$@" >$W/u 2>&1; do t=$((t-1)); [ $t -gt 0 ] || { cat $W/u; return 1; }; sleep 1; done; }
gone() { ! pgrep -f "$1" >/dev/null; }
logs() { grep -ah fdbmonitor /var/log/messages /var/log/daemon.log 2>/dev/null | tail -20 | cut -c1-300 | sed 's/^/    /'; grep -ah 'Severity="40"' $L/*.xml 2>/dev/null | tail -5 | cut -c1-600 | sed 's/^/    /'; }
C=/usr/local/etc/foundationdb; DB=/var/db/foundationdb; L=/var/log/foundationdb; CF=$C/fdb.cluster
SRV=/usr/local/sbin/fdbserver; MON=/usr/local/sbin/fdbmonitor; AG=/usr/local/lib/foundationdb/backup_agent/backup_agent
# cli SECONDS COMMAND [fdbcli options]: run one fdbcli command line.
cli() { local s c; s=$1 c=$2; shift 2; fdbcli --timeout $s "$@" --exec "$c"; }
# has WANTED SECONDS COMMAND [options]: its output has this text.
has() { local w r; w=$1; shift; cli "$@" > $W/has 2>&1; r=$?; cat $W/has; [ $r = 0 ] && grep -q -- "$w" $W/has; }
healthy() { has 'Healthy' 10 status; }
t() { python3.12 $D/fdbtest.py "$@"; }
listens() { sockstat -46l -q | awk '$2 ~ /^(fdb|backup)/ && $5 ~ /^tcp/ {print $6}' | sort -u; }
only() { x=$(listens | tr '\n' ' '); echo "listeners: $x"; [ "$x" = "$*${1:+ }" ]; }
runs_as() { u=$(ps -axo user,command | awk -v c="$1" 'index($2, c) == 1 {print $1}' | sort -u); echo "$1 runs as: $u"; [ "$u" = foundationdb ]; }
mode() { m=$(stat -f '%Su:%Sg:%Lp' "$1"); echo "$1 $m"; [ "$m" = "$2" ]; }
clean() { service foundationdb onestop >/dev/null 2>&1; until_ok 20 gone "^$SRV" || pkill -9 -f "^$SRV"; rm -rf $DB/data; }
df -h /var; sysctl hw.physmem; mount | grep -E ' on (/|/var) '

echo "== install"
for p in libeio libfmt foundationdb73-client foundationdb73-server; do yes install-$p $D/pkg-static add $D/$p.pkg; done
yes version sh -c 'fdbcli --version | grep 7.3.77'
yes libraries-found sh -c '! ldd /usr/local/sbin/fdb* /usr/local/bin/fdbcli /usr/local/lib/libfdb_c.so '$AG' 2>&1 | grep "not found"'
yes mode-db mode $DB foundationdb:foundationdb:750
yes mode-log mode $L foundationdb:foundationdb:750

echo "== first start"
no refuses-without-cluster-file service foundationdb onestart
no nothing-started pgrep -f "^$MON"
yes init service foundationdb oneinit
yes mode-cluster-file mode $CF foundationdb:foundationdb:640
cp $CF $W/cf; no init-never-replaces service foundationdb oneinit
yes cluster-file-kept cmp $CF $W/cf
# A small guest and quick restarts; everything else is the installed default.
sed -i '' -e 's/^restart-delay = 60/restart-delay = 2/' -e 's/^# memory = 8GiB/memory = 2GiB/' -e 's/^# cache-memory = .*/cache-memory = 256MiB/' $C/foundationdb.conf
cp $C/foundationdb.conf $W/conf
yes start service foundationdb onestart
yes server-up until_ok 20 pgrep -f "^$SRV" || logs
yes configure cli 60 'configure new single ssd' || logs
yes healthy until_ok 60 healthy || logs
no configure-new-twice cli 20 'configure new single ssd'
yes write has Committed 20 'writemode on; set hello world'
yes read has world 20 'get hello'
yes account-monitor runs_as $MON
yes account-server runs_as $SRV
yes account-backup-agent runs_as $AG
yes loopback-only only 127.0.0.1:4500
no others-cannot-read-data su -m nobody -c "ls $DB"
no others-cannot-read-logs su -m nobody -c "ls $L"
no others-cannot-read-cluster-file su -m nobody -c "cat $CF"
yes data-files-private sh -c "[ -n \"\$(find $DB -type f)\" ] && ! find $DB -type f -perm +077 | grep ."

echo "== transactions"
yes conflict t conflict
yes counter-exact t counter

echo "== metrics that needed fixes in the port"
cat > $W/metrics.py <<'P'
import json, sys
d = json.loads(sys.stdin.read()); p = list(d["cluster"]["processes"].values())[0]
m, disk = p["memory"], p["disk"]
print("memory", m, "disk busy", disk["busy"])
# The 7.3.77 source reported pages where it says bytes.
assert m["rss_bytes"] > 20 << 20 and m["used_bytes"] > m["rss_bytes"]
assert 0 <= disk["busy"] <= 1
P
metrics() { cli 20 'status json' > $W/js && python3.12 $W/metrics.py < $W/js; }
yes metrics until_ok 30 metrics

echo "== kill -9 during writes"
t write kill 40 $W/ack > $W/writer 2>&1 & WR=$!
k=0 bad=0; while [ $k -lt 5 ]; do sleep 5; P0=$(pgrep -f "^$SRV" | head -1); [ -n "$P0" ] && kill -9 $P0 && k=$((k+1)) || { [ $((bad=bad+1)) -lt 10 ] || break; }; done
[ $k = 5 ] && pass killed-5-times || fail "killed only $k times"
wait $WR && pass writers-continued || { fail writers-continued; logs; }
sed 's/^/    /' $W/writer
yes healthy-after-kills until_ok 60 healthy || logs
yes acknowledged-writes-survive t verify $W/ack
yes earlier-data-survives has world 20 'get hello'
# Everything at once, the monitor first: no orderly shutdown of any kind.
t write all 8 $W/ack2 > $W/writer2 2>&1 & WR=$!
sleep 6; pkill -9 -f "^$MON"; pkill -9 -f "^$SRV"
yes no-orphans until_ok 15 gone "^($SRV|$AG)"
yes start-after-kill service foundationdb onestart
wait $WR; sed 's/^/    /' $W/writer2
yes healthy-after-all-killed until_ok 60 healthy || logs
yes acknowledged-writes-survive-2 t verify $W/ack2

echo "== monitor, restart, stop"
pkill -9 -f "^$MON"; yes monitor-death-stops-server until_ok 15 gone "^($SRV|$AG)"
yes start-again service foundationdb onestart
yes status service foundationdb onestatus
yes restart service foundationdb onerestart
yes healthy-after-restart until_ok 60 healthy || logs
yes data-after-restart t verify $W/ack
yes stop service foundationdb onestop
yes nothing-left until_ok 15 gone "^($SRV|$MON|$AG)"
yes no-listeners only
no client-fails-without-server cli 5 'get hello'
yes start-third service foundationdb onestart
yes healthy-third until_ok 60 healthy || logs

echo "== configuration changes"
# fdbmonitor reloads foundationdb.conf 200 ms after the last change.  Quick rewrites in place (each truncates the file,
# then writes it) must give one reload and leave the server running; the control, writes a second apart, one each.
# Its info messages go to daemon.log (syslog.conf: daemon.info).
ML=/var/log/daemon.log
reloads() { tail -n +$(($1+1)) "$ML" | grep -c 'fdbmonitor.*Loading configuration'; }
at_least() { r=$(reloads $1); echo "reloads: $r"; [ "$r" -ge $2 ]; }
exactly() { sleep 3; r=$(reloads $1); echo "reloads: $r"; [ "$r" = $2 ]; }
cp $C/foundationdb.conf $W/same; P1=$(pgrep -f "^$SRV"); n0=$(wc -l < "$ML")
for i in 1 2 3 4 5 6; do cat $W/same > $C/foundationdb.conf; done
yes conf-quick-writes-reloaded until_ok 10 at_least $n0 1
yes conf-quick-writes-one-reload exactly $n0 1
yes conf-rewrite-keeps-server sh -c "[ -n '$P1' ] && [ \"\$(pgrep -f '^$SRV')\" = '$P1' ]"
n1=$(wc -l < "$ML")
for i in 1 2 3; do cat $W/same > $C/foundationdb.conf; sleep 1; done
yes conf-spaced-writes-reloaded until_ok 10 at_least $n1 3
yes conf-spaced-writes-one-each exactly $n1 3
yes healthy-after-conf-changes until_ok 30 healthy || logs

echo "== backup and restore"
# The backup agent writes the files as foundationdb: /var/backups (root, 0750) is closed to it.
B=/var/db/fdbtest-backup; install -d -o foundationdb -g foundationdb -m 0700 $B
yes backup timeout 180 fdbbackup start -d file://$B -w || { fdbbackup status 2>&1 | tail -5 | sed 's/^/    /'; logs; }
BU=$(ls -d $B/backup-* 2>/dev/null | head -1); [ -n "$BU" ] && pass backup-files || { fail backup-files; BU=$B/none; }
yes backup-describe timeout 60 fdbbackup describe -d file://$BU
yes wipe cli 30 'writemode on; clearrange "" \xff'
yes wiped has 'not found' 20 'get hello'
yes restore timeout 300 fdbrestore start -r file://$BU --dest-cluster-file $CF -w
yes restored-key has world 20 'get hello'
yes restored-data t verify $W/ack

echo "== TLS"
clean; T=$W/tls; mkdir -m 755 $T
ca() { openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 -subj "/CN=$1" -keyout $T/$1.key -out $T/$1.crt; }
# leaf CA NAME URI
leaf() { openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$2" -keyout $T/$2.key -out $T/$2.csr &&
	printf 'subjectAltName=URI:%s\nextendedKeyUsage=serverAuth,clientAuth\n' "$3" > $T/$2.ext &&
	openssl x509 -req -in $T/$2.csr -CA $T/$1.crt -CAkey $T/$1.key -CAcreateserial -days 2 -extfile $T/$2.ext -out $T/$2.crt; }
yes certificates eval 'ca ca && ca rogue && leaf ca server spiffe://demo.test/fdb/server && leaf ca server2 spiffe://demo.test/fdb/server && leaf ca client spiffe://demo.test/fdb/client && leaf ca other spiffe://demo.test/web && leaf rogue wrong spiffe://demo.test/fdb/client'
install -o foundationdb -m 0400 $T/server.key $C/fdb.key; install -m 0444 $T/server.crt $C/fdb.crt; install -m 0444 $T/ca.crt $C/ca.crt
echo "tls:$(openssl rand -hex 8)@127.0.0.1:4500:tls" > $CF
sed -i '' -e 's/^# \(tls-[a-z]*-file\)/\1/' -e 's|^# tls-verify-peers.*|tls-verify-peers = S.subjectAltName>=URI:spiffe://demo.test/fdb/|' \
	-e 's/^# knob_tls_cert.*/knob_tls_cert_refresh_delay_seconds = 2/' -e 's/^public-address = .*/public-address = auto:$ID:tls/' $C/foundationdb.conf
grep -E '^(tls|knob|public)' $C/foundationdb.conf | sed 's/^/    /'
# as NAME COMMAND...: with the certificate NAME of the test CA.
as() { (export FDB_TLS_CERTIFICATE_FILE=$T/$1.crt FDB_TLS_KEY_FILE=$T/$1.key FDB_TLS_CA_FILE=${CA:-$T/ca.crt}; shift; "$@"); }
yes tls-start service foundationdb onestart
yes tls-configure as client fdbcli --timeout 60 --exec 'configure new single ssd' || logs
yes tls-healthy until_ok 60 as client healthy || logs
yes tls-write as client has Committed 20 'writemode on; set secret tls'
yes tls-listener only 127.0.0.1:4500
no tls-refuses-wrong-ca as wrong cli 8 'get secret'
CA=$T/rogue.crt; no tls-client-refuses-server as wrong cli 8 'get secret'; unset CA
no tls-refuses-other-identity as other cli 8 'get secret'
no tls-refuses-no-certificate env FDB_TLS_CA_FILE=$T/ca.crt fdbcli --timeout 8 --exec 'get secret'
sed 's/:tls$//' $CF > $W/plain.cluster; no tls-refuses-plaintext cli 8 'get secret' -C $W/plain.cluster
yes tls-right-client-still-works as client has tls 20 'get secret'
yes tls-transactions as client t conflict
serial() { openssl s_client -connect 127.0.0.1:4500 -cert $T/client.crt -key $T/client.key -CAfile $T/ca.crt </dev/null 2>/dev/null | openssl x509 -noout -serial; }
is_serial() { s=$(serial); echo "$s"; [ "$s" = "$(openssl x509 -noout -serial -in $T/$1.crt)" ]; }
yes tls-certificate-before is_serial server; PB=$(pgrep -f "^$SRV")
install -o foundationdb -m 0400 $T/server2.key $C/fdb.key; install -m 0444 $T/server2.crt $C/fdb.crt
yes tls-certificate-renewed until_ok 30 is_serial server2
[ -n "$PB" ] && [ "$(pgrep -f "^$SRV")" = "$PB" ] && pass tls-renewed-without-restart || fail tls-renewed-without-restart
yes tls-works-after-renewal as client has tls 20 'get secret'
cp $T/wrong.crt $C/fdb.crt; service foundationdb onestop >/dev/null 2>&1; service foundationdb onestart >/dev/null 2>&1
no tls-mismatched-key-does-not-serve as client cli 10 'get secret'

echo "== three processes, two copies, one lost"
clean; cp $W/conf $C/foundationdb.conf
echo "three:$(openssl rand -hex 8)@127.0.0.1:4500,127.0.0.1:4501,127.0.0.1:4502" > $CF
for i in 4500 4501 4502; do printf '[fdbserver.%s]\nlocality-zoneid = z%s\nlocality-machineid = m%s\n' $i $i $i; done > $W/three
awk -v f=$W/three '/^\[fdbserver\.4500\]/ {while ((getline l < f) > 0) print l; next} {print}' $W/conf |
	sed -e 's/^memory = .*/memory = 1GiB/' -e 's/^cache-memory = .*/cache-memory = 128MiB/' > $C/foundationdb.conf
yes three-start service foundationdb onestart
yes three-configure cli 60 'configure new double ssd' || logs
yes three-healthy until_ok 90 healthy || logs
yes three-listeners only 127.0.0.1:4500 127.0.0.1:4501 127.0.0.1:4502
yes three-coordinators has 'Coordinators *- 3' 20 'status details'
t write three 40 $W/ack3 > $W/writer3 2>&1 & WR=$!
sleep 10
# Take one process out by editing the file: fdbmonitor must notice and stop it.
sed -i '' '/^\[fdbserver\.4502\]/,/^locality-machineid/d' $C/foundationdb.conf
yes three-one-removed until_ok 15 gone "^$SRV.*:4502"
sleep 5; pkill -9 -f "^$SRV.*:4501"
wait $WR && pass three-writers-continued || { fail three-writers-continued; logs; }
sed 's/^/    /' $W/writer3
yes three-all-acknowledged-survive t verify $W/ack3
# Rewritten in place: truncated first, written after.  fdbmonitor must end up with the whole file.
awk -v f=$W/three '/^\[fdbserver\.4500\]/ {while ((getline l < f) > 0) print l; next} {print}' $W/conf > $C/foundationdb.conf
yes three-rejoined until_ok 120 healthy || logs
yes three-verify-again t verify $W/ack3
clean
[ -z "$(ls /var/crash/*core* /*.core $DB/*.core 2>/dev/null)" ] && pass no-core-files || fail no-core-files
echo "FOUNDATIONDB_GUEST pass=$npass fail=$nfail"
[ $nfail = 0 ]
