#!/bin/sh
# Envoy, Envoy Gateway, the rate-limit service and Agent Router in a disposable guest.
# $D: pkg-static, envoy.pkg, envoy-ratelimit.pkg, envoy-gateway.pkg, agent-router.pkg, redis.pkg, backend.py, req.py, tls.py, udp.py,
# unit-{eg,ar}-{file,kube,config,host}.test, unit-ar-{aigw,extension}.test
# The guest needs python3.12.
D=${1:-/root/vm-extra.d}; W=$(mktemp -d /tmp/envoy.XXXXXX); chmod 755 $W
npass=0 nfail=0
pass() { npass=$((npass+1)); echo "PASS $*"; }
fail() { nfail=$((nfail+1)); echo "FAIL $*"; }
yes() { n=$1; shift; if "$@" >$W/out 2>&1; then pass "$n"; return 0; fi; fail "$n"; tail -15 $W/out | cut -c1-400 | sed 's/^/    /'; return 1; }
no() { n=$1; shift; if "$@" >$W/out 2>&1; then fail "$n (it succeeded)"; tail -5 $W/out | sed 's/^/    /'; else pass "$n"; fi; }
until_ok() { t=$1; shift; while ! "$@" >$W/u 2>&1; do t=$((t-1)); [ $t -gt 0 ] || { cat $W/u; return 1; }; sleep 1; done; }
gone() { ! pgrep -f "$1"; }
logs() { echo "    -- log $1"; grep -a "$1" /var/log/messages /var/log/daemon.log 2>/dev/null | tail -${2:-15} | cut -c1-400 | sed 's/^/    /'; }
req() { python3.12 $D/req.py "$@"; }
runs_as() { u=$(ps -axo user,command | awk -v c="$1" 'index($2, c) == 1 {print $1}' | sort -u); echo "$1 runs as: $u"; [ "$u" = "$2" ]; }
listens() { sockstat -46l -q | awk '$5 ~ /^tcp/ {print $2, $6}'; }
# wildcard PORTS...: the only listeners of the test programs that are not on loopback.
wildcard() { listens | grep -E '^(envoy|aigw|redis)' | grep -vE ' (127\.0\.0\.1|\[?::1\]?):' | sed 's/.*://' | sort -un | tr '\n' ' ' > $W/w; echo "not loopback: $(cat $W/w) wanted: $*"; listens; [ "$(cat $W/w)" = "$*${1:+ }" ]; }
loop() { for p in "$@"; do listens | grep -qE " (127\.0\.0\.1|\[?::1\]?):$p\$" || { echo "no loopback listener on $p"; listens; return 1; }; done; }
private() { x=$(find "$1" -mindepth 1 \( -type f -o -type d \) -perm +077); [ -n "$(find "$1" -name '*.key' -o -name '*key*' -type f | head -1)" ] || { echo "no key below $1"; find $1; return 1; }; [ -z "$x" ] || { ls -ld $x; return 1; }; }

echo "== install"
for p in envoy envoy-ratelimit envoy-gateway agent-router redis; do yes install-$p $D/pkg-static add $D/$p.pkg; done
mkdir -m 755 $W/s; python3.12 $D/backend.py $W/backend.log $W/s/http.sock >$W/backend.out 2>&1 & BE=$!
yes backend-up until_ok 10 req 200 http://127.0.0.1:3000/
install -m 0444 $D/req.py $W/req.py	# for checks as other accounts, which cannot read $D
ADMIN=/var/run/envoy/admin/admin.sock

# back NAME COMMAND CHECK...: kill the server; daemon(8) must bring another one that passes CHECK.
back() { n=$1 c=$2; shift 2; p=$(pgrep -f "^$c" | head -1); [ -n "$p" ] && kill -9 $p; until_ok 30 "$@" && q=$(pgrep -f "^$c" | head -1) && [ -n "$p" ] && [ -n "$q" ] && [ "$p" != "$q" ] && pass "$n" || fail "$n ($p -> $q)"; }
# After "service stop", no longer than the restart delay may bring it back.
stays_gone() { sleep 7; ! pgrep -f "^$1" >/dev/null; }

echo "== envoy"
C=/usr/local/etc/envoy
yes envoy-version sh -c 'envoy --version | grep 1.40.2'
yes envoy-sample-installed cmp $C/envoy.yaml.sample $C/envoy.yaml
rm $C/envoy.yaml
no envoy-needs-config service envoy onestart
cp $C/envoy.yaml.sample $C/envoy.yaml
yes envoy-sample-valid service envoy configtest
yes envoy-starts service envoy onestart
yes envoy-proxies until_ok 20 req 200 http://127.0.0.1:10000/hello
grep -q 'GET /hello' $W/backend.log && pass envoy-reached-backend || fail envoy-reached-backend
yes envoy-account runs_as /usr/local/bin/envoy envoy
yes envoy-loopback loop 10000
no envoy-admin-not-on-tcp loop 9901
yes envoy-admin-answers sh -c "python3.12 $D/req.py 200 http://admin/server_info -u $ADMIN | grep LIVE"
yes envoy-admin-directory sh -c "stat -f '%Su %Lp' ${ADMIN%/*} | grep -x 'envoy 700'"
yes envoy-admin-own-account su -m envoy -c "python3.12 $W/req.py 200 http://admin/ready -u $ADMIN"
no envoy-admin-other-account su -m nobody -c "python3.12 $W/req.py 200 http://admin/ready -u $ADMIN"
grep -q PermissionError $W/out && pass envoy-admin-refused-by-mode || fail envoy-admin-refused-by-mode
yes envoy-no-wildcard wildcard
dd if=/dev/random of=$W/big bs=1m count=24 2>/dev/null
yes envoy-body-24m req 200 http://127.0.0.1:10000/echo -f $W/big -H 'Content-Type: application/octet-stream' -o $W/big.out
yes envoy-body-intact cmp $W/big $W/big.out
P1=$(pgrep -x envoy); echo 'static_resources: [' > $C/envoy.yaml
no envoy-bad-config-restart service envoy onerestart
[ -n "$P1" ] && [ "$(pgrep -x envoy)" = "$P1" ] && pass envoy-kept-running || fail envoy-kept-running
service envoy onestop >/dev/null 2>&1
no envoy-bad-config-start service envoy onestart
yes envoy-stopped until_ok 10 gone '^/usr/local/bin/envoy '
# TLS, IPv6 loopback, a unix-socket upstream and an upstream that is down.
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 -subj /CN=localhost -addext 'subjectAltName=DNS:localhost' -keyout $W/k.pem -out $W/c.pem 2>/dev/null
install -o envoy -m 0400 $W/k.pem $C/k.pem; install -m 0444 $W/c.pem $C/c.pem
python3.12 - > $C/envoy.yaml <<'P'
import json
T = "type.googleapis.com/envoy.extensions."
def lis(name, addr, port, cluster, tls=False):
    fc = {"filters": [{"name": "envoy.filters.network.http_connection_manager", "typed_config": {"@type": T + "filters.network.http_connection_manager.v3.HttpConnectionManager",
        "stat_prefix": name, "route_config": {"virtual_hosts": [{"name": "v", "domains": ["*"], "routes": [{"match": {"prefix": "/"}, "route": {"cluster": cluster}}]}]},
        "http_filters": [{"name": "envoy.filters.http.router", "typed_config": {"@type": T + "filters.http.router.v3.Router"}}]}}]}
    if tls: fc["transport_socket"] = {"name": "envoy.transport_sockets.tls", "typed_config": {"@type": T + "transport_sockets.tls.v3.DownstreamTlsContext",
        "common_tls_context": {"tls_certificates": [{"certificate_chain": {"filename": "/usr/local/etc/envoy/c.pem"}, "private_key": {"filename": "/usr/local/etc/envoy/k.pem"}}]}}}
    return {"name": name, "address": {"socket_address": {"address": addr, "port_value": port}}, "filter_chains": [fc]}
def clu(name, address): return {"name": name, "type": "STATIC", "connect_timeout": "1s", "load_assignment": {"cluster_name": name, "endpoints": [{"lb_endpoints": [{"endpoint": {"address": address}}]}]}}
sa = lambda p: {"socket_address": {"address": "127.0.0.1", "port_value": p}}
print(json.dumps({"admin": {"address": {"pipe": {"path": "ADMIN"}}}, "static_resources": {
    "listeners": [lis("tls", "127.0.0.1", 10443, "tcp", True), lis("v6", "::1", 10006, "tcp"), lis("uds", "127.0.0.1", 10001, "uds"), lis("down", "127.0.0.1", 10002, "down")],
    "clusters": [clu("tcp", sa(8080)), clu("uds", {"pipe": {"path": "SOCK"}}), clu("down", sa(9))]}}))
P
sed -i '' "s|SOCK|$W/s/http.sock|; s|ADMIN|$ADMIN|" $C/envoy.yaml
yes envoy-second-config service envoy onestart
yes envoy-tls until_ok 20 req 200 https://localhost:10443/tls -c $W/c.pem
yes envoy-ipv6 req 200 'http://[::1]:10006/v6'
yes envoy-unix-upstream req 200 http://127.0.0.1:10001/uds
yes envoy-dead-upstream-503 req 503 http://127.0.0.1:10002/
yes envoy-stats sh -c "python3.12 $D/req.py 200 http://admin/server_info -u $ADMIN | grep LIVE"
back envoy-killed-comes-back '/usr/local/bin/envoy ' req 200 http://127.0.0.1:10001/uds
yes envoy-admin-after-kill until_ok 10 python3.12 $D/req.py 200 http://admin/ready -u $ADMIN
yes envoy-stops service envoy onestop
yes envoy-gone until_ok 10 gone '^/usr/local/bin/envoy '
yes envoy-stays-stopped stays_gone '/usr/local/bin/envoy '

echo "== envoy UDP"
# A second loopback address: an answer from a wildcard listener must come from the address asked.
ifconfig lo0 inet 127.0.0.2/32 alias
python3.12 $D/udp.py serve 5005 >$W/udp.out 2>&1 & UB=$!
udp() { python3.12 $D/udp.py ask "$@"; }
yes udp-backend-up until_ok 10 udp 127.0.0.1 5005
python3.12 - > $C/envoy.yaml <<'P'
import json
F = "type.googleapis.com/envoy.extensions.filters.udp.udp_proxy.v3."
def lis(name, addr, port, **kw):
    return {"name": name, "address": {"socket_address": {"protocol": "UDP", "address": addr, "port_value": port, **kw}},
        "listener_filters": [{"name": "envoy.filters.udp_listener.udp_proxy", "typed_config": {"@type": F + "UdpProxyConfig", "stat_prefix": name,
            "matcher": {"on_no_match": {"action": {"name": "route", "typed_config": {"@type": F + "Route", "cluster": "udp"}}}}}}]}
print(json.dumps({"admin": {"address": {"pipe": {"path": "/var/run/envoy/admin/admin.sock"}}}, "static_resources": {
    "listeners": [lis("one", "127.0.0.1", 10053), lis("dual", "::", 10054, ipv4_compat=True), lis("any", "0.0.0.0", 10055)],
    "clusters": [{"name": "udp", "type": "STATIC", "connect_timeout": "1s", "load_assignment": {"cluster_name": "udp", "endpoints": [{"lb_endpoints": [
        {"endpoint": {"address": {"socket_address": {"protocol": "UDP", "address": "127.0.0.1", "port_value": 5005}}}}]}]}}]}}))
P
yes udp-starts service envoy onestart
yes udp-loopback-listener until_ok 20 udp 127.0.0.1 10053
yes udp-loopback-listener-1400 udp 127.0.0.1 10053 1400
yes udp-dual-ipv6-client udp ::1 10054
yes udp-dual-ipv4-client udp 127.0.0.1 10054
yes udp-dual-ipv4-second-address udp 127.0.0.2 10054
yes udp-any-ipv4-client udp 127.0.0.1 10055
yes udp-any-ipv4-second-address udp 127.0.0.2 10055
no udp-any-not-ipv6 udp ::1 10055
no udp-loopback-listener-other-address udp 127.0.0.2 10053
no udp-wrong-port udp 127.0.0.1 10056
yes udp-still-serving udp 127.0.0.2 10055
yes udp-stops service envoy onestop
yes udp-gone until_ok 10 gone '^/usr/local/bin/envoy '
kill $UB; ifconfig lo0 inet 127.0.0.2 -alias

echo "== gateway"
E=/usr/local/etc/envoy-gateway; cp $E/standalone.yaml.sample $E/standalone.yaml; mkdir -p $E/resources
H='Host: www.example.com'; U=http://127.0.0.1:8888
sed 's/address: 0\.0\.0\.0.*/address: 127.0.0.1/' /usr/local/share/examples/envoy-gateway/quickstart.yaml > $E/resources/route.yaml
service envoy_gateway onestart >/dev/null 2>&1; sleep 4
no gw-refuses-without-certs req 200 $U/ -H "$H"
service envoy_gateway onestop >/dev/null 2>&1; until_ok 10 gone 'bin/envoy-gateway server'
yes gw-certgen su -m envoy_gateway -c 'envoy-gateway certgen --local --config-home /var/db/envoy-gateway/config'
yes gw-certs-private private /var/db/envoy-gateway/config
gwup() { until_ok ${1:-60} req 200 $U/up -H "$H"; }
yes gw-starts service envoy_gateway onestart
yes gw-routes gwup || logs envoy-gateway
yes gw-other-host-404 req 404 $U/ -H 'Host: other.example.com'
yes gw-account runs_as /usr/local/bin/envoy-gateway envoy_gateway
yes gw-envoy-account runs_as /usr/local/bin/envoy envoy_gateway
yes gw-loopback loop 18000 18002 19000 19001
yes gw-wildcard until_ok 15 wildcard 8888 19003 || logs envoy-gateway 8
no gw-no-ratelimit-unasked pgrep -f bin/envoy-ratelimit
sed -i '' 's/"www.example.com"/"new.example.com"/' $E/resources/route.yaml
yes gw-reload-new-host until_ok 30 req 200 $U/ -H 'Host: new.example.com'
yes gw-reload-old-host-404 until_ok 10 req 404 $U/ -H "$H"
sed -i '' 's/"new.example.com"/"www.example.com"/' $E/resources/route.yaml
yes gw-reload-back gwup 30
yes gw-stops service envoy_gateway onestop
yes gw-nothing-left until_ok 10 gone 'bin/envoy'
service envoy_gateway onestart >/dev/null 2>&1; gwup >/dev/null
pkill -9 -f '^/usr/local/bin/envoy-gateway server'; yes gw-killed-takes-envoy until_ok 10 gone '^/usr/local/bin/envoy '
service envoy_gateway onestop >/dev/null 2>&1
service envoy_gateway onestart >/dev/null 2>&1; gwup >/dev/null
pkill -9 -f '^/usr/local/bin/envoy '; yes gw-exits-when-envoy-dies until_ok 30 gone 'bin/envoy-gateway server'
service envoy_gateway onestop >/dev/null 2>&1

echo "== gateway: exit status, certificates"
K=/var/db/envoy-gateway/config/certs
# gwrun: the controller without the rc script, in the background; its output is $W/gw.out, its exit status $W/gw.rc.
gwrun() { rm -f $W/gw.rc; { cd /; su -m envoy_gateway -c "exec /usr/local/bin/envoy-gateway server --config-path $E/standalone.yaml" >$W/gw.out 2>&1; echo $? >$W/gw.rc; } & }
gwended() { until_ok ${1:-30} test -s $W/gw.rc; }
gwstop() { pkill -TERM -f '^/usr/local/bin/envoy-gateway server'; gwended 40; until_ok 10 gone 'bin/envoy'; }
gwrun; yes gw-hand-routes gwup || tail -15 $W/gw.out
yes gw-hand-stop gwstop
[ "$(cat $W/gw.rc)" = 0 ] && pass gw-stopped-exits-0 || fail "gw-stopped-exits-0 ($(cat $W/gw.rc))"
gwrun; yes gw-hand-routes-2 gwup
pkill -TERM -f '^/usr/local/bin/envoy '; yes gw-envoy-sigterm-ends-controller gwended 40
x=$(cat $W/gw.rc); [ "${x:-0}" -gt 0 ] && [ "$x" -lt 128 ] && pass gw-envoy-sigterm-exits-nonzero || { fail "gw-envoy-sigterm-exits-nonzero ($x)"; tail -5 $W/gw.out | cut -c1-300; }
pkill -9 -f 'bin/envoy'; until_ok 10 gone 'bin/envoy'
cp -Rp $K $W/certs.saved
# A key kept elsewhere, readable but not owned by the service account.
install -d -m 0755 /usr/local/etc/gwkeys; install -o root -g envoy_gateway -m 0440 $K/envoy/tls.key /usr/local/etc/gwkeys/envoy.key
rm $K/envoy/tls.key; ln -s /usr/local/etc/gwkeys/envoy.key $K/envoy/tls.key; chown -h envoy_gateway $K/envoy/tls.key
yes gw-symlinked-key-starts service envoy_gateway onestart
yes gw-symlinked-key-routes gwup || logs envoy-gateway
[ -L $K/envoy/tls.key ] && [ "$(stat -f '%Su %Lp' /usr/local/etc/gwkeys/envoy.key)" = "root 440" ] && pass gw-symlinked-key-untouched || fail gw-symlinked-key-untouched
service envoy_gateway onestop >/dev/null 2>&1; until_ok 10 gone 'bin/envoy'
# counted CLUSTER COUNTER VALUE: Envoy's TLS counter for that upstream has a value that matches VALUE.  Since 1.39 Envoy no longer
# tells clients why a connection to an upstream failed.  The proxy's admin listener has a port of its own choice on loopback.
counted() {
	for p in $(listens | awk '$1 == "envoy" {print $2}' | sed -n 's/^127\.0\.0\.1://p' | sort -un); do
		req 200 http://127.0.0.1:$p/stats -o $W/stats >/dev/null 2>&1 && grep -q '^server\.live:' $W/stats || continue
		grep "^cluster\..*$1.*\.ssl\." $W/stats
		grep -qE "^cluster\..*$1.*\.ssl\.$2: $3\$" $W/stats; return
	done
	echo "no admin listener of Envoy"; return 2
}
# certs NAMES: replace the server's and the proxies' certificates with ones made elsewhere; the server's has the DNS names NAMES.
certs() {
	c=$W/ca.$1; mkdir -p $c
	openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=envoy-gateway -keyout $c/ca.key -out $c/ca.crt 2>/dev/null || return 1
	for t in "envoy-gateway DNS:$1" 'envoy DNS:*.envoy-gateway-system'; do
		openssl req -newkey rsa:2048 -nodes -subj "/CN=${t%% *}" -keyout $c/tls.key -out $c/csr 2>/dev/null || return 1
		echo "subjectAltName=${t#* }" > $c/ext
		openssl x509 -req -in $c/csr -CA $c/ca.crt -CAkey $c/ca.key -CAcreateserial -days 2 -extfile $c/ext -out $c/tls.crt 2>/dev/null || return 1
		rm -f $K/${t%% *}/tls.key
		for x in ca.crt tls.crt tls.key; do install -o envoy_gateway -g envoy_gateway -m 0600 $c/$x $K/${t%% *}/$x || return 1; done
	done
}
# Certificates of the package before this one: the name localhost only.
yes gw-old-certs-made certs localhost
yes gw-old-certs-start service envoy_gateway onestart
yes gw-old-certs-route gwup || logs envoy-gateway
service envoy_gateway onestop >/dev/null 2>&1; until_ok 10 gone 'bin/envoy'
# Certificates made for the Kubernetes provider: the name envoy-gateway, not localhost.
yes gw-kube-certs-made certs envoy-gateway
yes gw-kube-certs-start service envoy_gateway onestart
yes gw-kube-certs-route gwup || logs envoy-gateway
service envoy_gateway onestop >/dev/null 2>&1; until_ok 10 gone 'bin/envoy'
yes gw-other-name-made certs other.example.com
gwrun; yes gw-other-name-refused until_ok 60 counted xds_cluster fail_verify_san '[1-9][0-9]*'
no gw-other-name-no-route req 200 $U/ -H "$H"
gwstop
rm -rf $K; cp -Rp $W/certs.saved $K; rm -rf $W/certs.saved
yes gw-restored-certs-start service envoy_gateway onestart
yes gw-restored-certs-route gwup
service envoy_gateway onestop >/dev/null 2>&1; until_ok 10 gone 'bin/envoy'

echo "== gateway: https backends and the system trust store"
for n in known unknown; do
	openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=Guest $n CA" -keyout $W/$n-ca.key -out $W/$n-ca.pem 2>/dev/null
	openssl req -newkey rsa:2048 -nodes -subj /CN=tls.test -keyout $W/$n.key -out $W/$n.csr 2>/dev/null
	echo 'subjectAltName=DNS:tls.test' > $W/ext; openssl x509 -req -in $W/$n.csr -CA $W/$n-ca.pem -CAkey $W/$n-ca.key -CAcreateserial -days 2 -extfile $W/ext -out $W/$n.pem 2>/dev/null
done
python3.12 $D/tls.py 3443 $W/known.pem $W/known.key & T1=$!
python3.12 $D/tls.py 3444 $W/unknown.pem $W/unknown.key & T2=$!
for x in known:3443 unknown:3444; do cat <<Y; done > $E/resources/tls.yaml
---
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: tls-${x%:*}
spec:
  parentRefs:
    - name: eg
  hostnames: ["${x%:*}.example.com"]
  rules:
    - backendRefs:
        - group: gateway.envoyproxy.io
          kind: Backend
          name: tls-${x%:*}
---
apiVersion: gateway.envoyproxy.io/v1alpha1
kind: Backend
metadata:
  name: tls-${x%:*}
spec:
  endpoints:
    - ip:
        address: 127.0.0.1
        port: ${x#*:}
---
apiVersion: gateway.networking.k8s.io/v1
kind: BackendTLSPolicy
metadata:
  name: tls-${x%:*}
spec:
  targetRefs:
    - group: gateway.envoyproxy.io
      kind: Backend
      name: tls-${x%:*}
  validation:
    wellKnownCACertificates: System
    hostname: tls.test
Y
tlsreq() { req $1 $U/ -H "Host: $2.example.com"; }
says() { say=$1; shift; "$@" >$W/s.out 2>&1; r=$?; cat $W/s.out; [ $r = 0 ] && grep -q "$say" $W/s.out; }
trust() { install -m 0444 $W/$1-ca.pem /usr/local/share/certs/guest-$1-ca.pem && certctl rehash; }
mkdir -p /usr/local/share/certs
yes tls-ca-added trust known
yes tls-gw-starts service envoy_gateway onestart; gwup >/dev/null
yes tls-known-ca-works until_ok 30 says 'tls backend' tlsreq 200 known || logs envoy-gateway
yes tls-unknown-ca-refused until_ok 30 tlsreq 503 unknown
yes tls-unknown-ca-is-the-reason until_ok 30 counted tls-unknown fail_verify_error '[1-9][0-9]*'
yes tls-known-ca-handshakes counted tls-known handshake '[1-9][0-9]*'
yes tls-known-ca-not-counted counted tls-known fail_verify_error 0
# The missing CA was the only reason.
service envoy_gateway onestop >/dev/null 2>&1; until_ok 10 gone 'bin/envoy'
yes tls-second-ca-added trust unknown
yes tls-gw-restarts service envoy_gateway onestart; gwup >/dev/null
yes tls-control-second-ca-works until_ok 30 says 'tls backend' tlsreq 200 unknown
service envoy_gateway onestop >/dev/null 2>&1; until_ok 10 gone 'bin/envoy'
kill $T1 $T2; rm -f $E/resources/tls.yaml /usr/local/share/certs/guest-*-ca.pem; certctl rehash >/dev/null 2>&1

echo "== gateway with global rate limiting"
redis() { redis-server --bind 127.0.0.1 --port 6379 --save '' --daemonize yes --logfile $W/redis.log; until_ok 10 redis-cli ping; }
yes redis-up redis
cat >> $E/standalone.yaml <<'Y'
rateLimit:
  failClosed: true
  timeout: 1s
  backend:
    type: Redis
    redis:
      url: 127.0.0.1:6379
Y
# No policy yet, so the service has no limits to load.  Its default grace is 30 seconds.
yes rl-idle-starts service envoy_gateway onestart
yes rl-idle-routes gwup || logs envoy-gateway
yes rl-idle-service-runs until_ok 10 pgrep -f '^/usr/local/bin/envoy-ratelimit'
t0=$(date +%s); yes rl-idle-stops service envoy_gateway onestop; t=$(($(date +%s)-t0))
[ $t -le 10 ] && pass "rl-idle-stops-soon ($t s)" || fail "rl-idle-stops-soon ($t s)"
yes rl-idle-nothing-left until_ok 10 gone 'bin/envoy'
sed -i '' 's/url: 127.0.0.1:6379$/url: 127.0.0.1:6379,127.0.0.1:6380/' $E/standalone.yaml
gwrun; yes rl-redis-list-ends-controller gwended 60 || gwstop
x=$(cat $W/gw.rc); [ "${x:-0}" -gt 0 ] && pass rl-redis-list-refused || fail "rl-redis-list-refused ($x)"
yes rl-redis-list-reason grep -a 'supports a single Redis server' $W/gw.out
sed -i '' 's/,127.0.0.1:6380$//' $E/standalone.yaml; pkill -9 -f bin/envoy
gwrun; yes rl-control-one-server until_ok 60 sh -c "pgrep -f '^/usr/local/bin/envoy-ratelimit' && python3.12 $D/req.py 200 $U/ -H '$H'" || tail -15 $W/gw.out
gwstop
cat > $E/resources/limit.yaml <<'Y'
apiVersion: gateway.envoyproxy.io/v1alpha1
kind: BackendTrafficPolicy
metadata:
  name: limit
spec:
  targetRefs:
    - group: gateway.networking.k8s.io
      kind: HTTPRoute
      name: backend
  rateLimit:
    type: Global
    global:
      rules:
        - clientSelectors:
            - headers:
                - name: x-user
                  type: Distinct
          limit:
            requests: 3
            unit: Day
Y
sysrc -q envoy_gateway_env='GUEST_SECRET=sentinel ENVOY_RATELIMIT_LOG_LEVEL=debug' >/dev/null
yes rl-starts service envoy_gateway onestart
yes rl-routes gwup || logs envoy-gateway
yes rl-account runs_as /usr/local/bin/envoy-ratelimit envoy_gateway
yes rl-loopback loop 18001 18080 18081
yes rl-wildcard until_ok 15 wildcard 8888 19003 || { grep -a 19003 /var/log/messages /var/log/daemon.log | tail -8 | cut -c1-700; find /var/db/envoy-gateway /var/run/envoy-gateway -type f | head -40; }
no rl-debug-closed sh -c 'sockstat -46l | grep -E "envoy-rat.*:6070"'
R=$(pgrep -f '^/usr/local/bin/envoy-ratelimit' | head -1)
yes rl-env-read sh -c "procstat -e $R | grep -q LOG_LEVEL=debug"
no rl-env-no-secret sh -c "procstat -e $R | grep GUEST_SECRET"
# The limit reaches Envoy and the service separately: wait until some user is refused.
limited() { for i in 1 2 3 4; do req 200 $U/ -H "$H" -H "x-user: $1" >/dev/null || break; done; req 429 $U/ -H "$H" -H "x-user: $1"; }
probe() { probe_n=$((${probe_n:-0}+1)); limited probe$probe_n; }
yes rl-enforced until_ok 30 probe || logs envoy-gateway 25
for i in 1 2 3; do yes rl-alice-$i req 200 $U/ -H "$H" -H 'x-user: alice'; done
yes rl-alice-4-refused req 429 $U/ -H "$H" -H 'x-user: alice'
yes rl-bob-unaffected req 200 $U/ -H "$H" -H 'x-user: bob'
yes rl-counted-in-redis sh -c 'redis-cli --scan | grep alice'
redis-cli shutdown nosave >/dev/null 2>&1; sleep 2
no rl-fails-closed req 200 $U/ -H "$H" -H 'x-user: carol'; cut -c1-160 $W/out | sed 's/^/    NOTE without Redis: /' | head -1
redis >/dev/null; yes rl-recovers until_ok 30 req 200 $U/ -H "$H" -H 'x-user: dave'
t0=$(date +%s); yes rl-stops service envoy_gateway onestop; echo "    NOTE stop took $(($(date +%s)-t0)) s"
yes rl-nothing-left until_ok 10 gone 'bin/envoy'
service envoy_gateway onestart >/dev/null 2>&1; gwup >/dev/null
pkill -9 -f '^/usr/local/bin/envoy-gateway server'; yes rl-killed-takes-children until_ok 10 gone '^/usr/local/bin/envoy'
service envoy_gateway onestop >/dev/null 2>&1; service envoy_gateway onestart >/dev/null 2>&1; gwup >/dev/null
pkill -9 -f '^/usr/local/bin/envoy-ratelimit'; yes rl-exits-when-service-dies until_ok 30 gone 'bin/envoy'
service envoy_gateway onestop >/dev/null 2>&1
sysrc -q envoy_gateway_ratelimit_stop_grace=100000 >/dev/null; no rl-grace-too-large service envoy_gateway onestart
grep -q 'must be less than rcshutdown_timeout' $W/out && pass rl-grace-reason || fail rl-grace-reason
sysrc -q envoy_gateway_ratelimit_stop_grace=5 envoy_gateway_env='ENVOY_GATEWAY_HOST_XDS_ADDRESS=192.0.2.1' >/dev/null
service envoy_gateway onestart >/dev/null 2>&1; sleep 5; no rl-bad-xds-address pgrep -f '^/usr/local/bin/envoy-gateway server'
service envoy_gateway onestop >/dev/null 2>&1; pkill -f bin/envoy; sleep 1

echo "== agent router"
A=/usr/local/etc/agent-router; M=http://127.0.0.1:1975/v1/chat/completions
cp $A/config.yaml.sample $A/config.yaml; cp -p $A/environment.sample $A/environment
[ "$(stat -f '%Su:%Sg %Lp' $A/environment)" = root:agent_router\ 640 ] && pass ar-environment-mode || fail "ar-environment-mode ($(stat -f '%Su:%Sg %Lp' $A/environment))"
arrun() { pgrep -f '^/usr/local/bin/aigw run'; }
service agent_router onestart >/dev/null 2>&1; sleep 3; no ar-refuses-empty-seeds arrun; service agent_router onestop >/dev/null 2>&1
seed() { printf "AIGW_MCP_SESSION_ENCRYPTION_SEED='%s'\nAIGW_FILE_ID_ENCRYPTION_SEED='%s'\nOPENAI_API_KEY='sentinel-key'\n" "$1" "$2" > $A/environment; }
seed default-insecure-seed default-insecure-seed
service agent_router onestart >/dev/null 2>&1; sleep 3; no ar-refuses-default-seeds arrun; service agent_router onestop >/dev/null 2>&1
S1=$(openssl rand -hex 32); seed $S1 $(openssl rand -hex 32)
chat() { req $1 $M -H "x-user: $3" -d "{\"model\":\"$2\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]$4}"; }
yes ar-starts service agent_router onestart
yes ar-chat until_ok 90 chat 200 local-test u || logs agent-router 25
yes ar-chat-answer sh -c "grep 'hello from the model' $W/u"
yes ar-stream sh -c "python3.12 $D/req.py 200 $M -d '{\"model\":\"local-test\",\"stream\":true,\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}' | grep -F '[DONE]'"
no ar-unknown-model chat 200 no-such-model u
yes ar-account runs_as /usr/local/bin/aigw agent_router
yes ar-envoy-account runs_as /usr/local/bin/envoy agent_router
yes ar-loopback loop 1975 18000 18002 19000 19001 1064 1061 9856
yes ar-wildcard until_ok 15 wildcard 19003
# ask WANT HEADER...: one chat request with the given headers; the answer is in $W/u or $W/out.
ask() { w=$1; shift; req $w $M -d '{"model":"local-test","messages":[{"role":"user","content":"hi"}]}' "$@"; }
for h in 'Origin: http://localhost:3000' 'Origin: http://127.0.0.1' 'Host: localhost:1975' 'Host: 127.0.0.1:1975'; do yes "ar-local-passes ($h)" ask 200 -H "$h"; done
for h in 'Origin: https://www.example.com' 'Origin: http://localhost.example.com' 'Host: www.example.com' 'Host: www.example.com:1975'; do
	yes "ar-foreign-refused ($h)" says 'RBAC: access denied' ask 403 -H "$h"; done
yes ar-state-private private /var/db/agent-router
yes ar-metrics sh -c "python3.12 -c 'import urllib.request as u; print(u.urlopen(\"http://127.0.0.1:1064/metrics\").read().decode())' | grep gen_ai"
no ar-seed-not-in-args sh -c "ps -axww -o command | grep -v grep | grep $S1"
yes ar-stops service agent_router onestop
yes ar-nothing-left until_ok 15 gone 'bin/(envoy|aigw)'
cp -p $A/environment $W/environment.saved; echo "AIGW_LISTEN_ADDRESS='0.0.0.0'" >> $A/environment
yes ar-open-starts service agent_router onestart
yes ar-open-chat until_ok 90 chat 200 local-test u || logs agent-router 25
yes ar-open-wildcard until_ok 15 wildcard 1975 19003
yes ar-open-other-host-passes ask 200 -H 'Host: www.example.com'
yes ar-open-foreign-origin-refused says 'RBAC: access denied' ask 403 -H 'Origin: https://www.example.com'
service agent_router onestop >/dev/null 2>&1; until_ok 15 gone 'bin/(envoy|aigw)'
cp -p $W/environment.saved $A/environment; rm $W/environment.saved

echo "== agent router started by hand, without seeds"
Q=$W/hand; install -d -o agent_router -g agent_router -m 0700 $Q $Q/config $Q/data $Q/state $Q/run
hand() { (cd /; exec su -m agent_router -c "exec env -u AIGW_MCP_SESSION_ENCRYPTION_SEED -u AIGW_FILE_ID_ENCRYPTION_SEED HOME=$Q AIGW_CONFIG_HOME=$Q/config AIGW_DATA_HOME=$Q/data AIGW_STATE_HOME=$Q/state AIGW_RUNTIME_DIR=$Q/run /usr/local/bin/aigw run $A/config.yaml") >$W/hand.out 2>&1 & }
handstop() { pkill -TERM -f '^/usr/local/bin/aigw run'; until_ok 40 gone 'bin/(envoy|aigw)'; }
seeds() { cat $Q/config/mcp-session-encryption-seed && cat $Q/config/file-id-encryption-seed; }
hand; yes hand-chat until_ok 90 ask 200 || tail -15 $W/hand.out
yes hand-seeds-made seeds; seeds > $W/seeds.1 2>/dev/null
[ "$(grep -cE '^.{20,}$' $W/seeds.1)" = 2 ] && [ "$(sort -u $W/seeds.1 | grep -c .)" = 2 ] && ! grep -q default-insecure $W/seeds.1 && pass hand-seeds-random || fail hand-seeds-random
yes hand-seeds-private sh -c "stat -f '%Su %Lp' $Q/config/*-seed | sort | uniq -c | grep -E '^ *2 agent_router 600$'"
yes hand-stops handstop
hand; yes hand-chat-again until_ok 90 ask 200; seeds > $W/seeds.2 2>/dev/null
[ -s $W/seeds.2 ] && cmp -s $W/seeds.1 $W/seeds.2 && pass hand-seeds-kept || fail hand-seeds-kept
handstop; rm $Q/config/mcp-session-encryption-seed
hand; yes hand-chat-third until_ok 90 ask 200; seeds > $W/seeds.3 2>/dev/null
[ "$(sed -n 1p $W/seeds.3)" != "$(sed -n 1p $W/seeds.1)" ] && [ "$(sed -n 2p $W/seeds.3)" = "$(sed -n 2p $W/seeds.1)" ] && [ -n "$(sed -n 1p $W/seeds.3)" ] && pass hand-seed-replaced || fail hand-seed-replaced
handstop

echo "== agent router with a token budget"
sed -i '' 's/^        - name: local-model$/&\
  llmRequestCosts:\
    - metadataKey: llm_total_token\
      type: TotalToken/' $A/config.yaml
cat >> $A/config.yaml <<'Y'
---
apiVersion: gateway.envoyproxy.io/v1alpha1
kind: BackendTrafficPolicy
metadata:
  name: budget
  namespace: default
spec:
  targetRefs:
    - name: local-gateway
      kind: Gateway
      group: gateway.networking.k8s.io
  rateLimit:
    type: Global
    global:
      rules:
        - clientSelectors:
            - headers:
                - name: x-user
                  type: Distinct
          limit:
            requests: 25
            unit: Day
          cost:
            request:
              from: Number
              number: 0
            response:
              from: Metadata
              metadata:
                namespace: io.envoy.ai_gateway
                key: llm_total_token
Y
grep -c llm_total_token $A/config.yaml | grep -qx 2 && pass tb-config || fail tb-config
redis-cli flushall >/dev/null; echo "AIGW_RATELIMIT_REDIS_URL='127.0.0.1:6379'" >> $A/environment; sysrc -q agent_router_flags=--debug >/dev/null
yes tb-starts service agent_router onestart
yes tb-chat until_ok 90 chat 200 local-test warm || {
	logs agent-router 5000 > $W/tb.log; grep -aiE 'error|warn|reject|invalid|fail|panic' $W/tb.log | awk '!s[substr($0,40,160)]++' | head -40
	echo "    -- last"; tail -25 $W/tb.log; listens | grep envoy; ps -axo user,pid,command | grep -E 'aigw|envoy' | cut -c1-200
	for f in $(find /var/db/agent-router -path '*runs*' -type f | tail -12); do echo "    -- $f"; tail -5 $f | cut -c1-600; done; }
R=$(pgrep -f '^/usr/local/bin/envoy-ratelimit' | head -1)
yes tb-ratelimit-running test -n "$R"
no tb-secrets-not-passed sh -c "procstat -e $R | grep -E 'sentinel-key|$S1'"
spend() { chat $1 local-test $2; r=$?; sleep 1; return $r; }
exhaust() { ex_n=$((${ex_n:-0}+1)); for i in 1 2 3; do spend 200 ex$ex_n >/dev/null || break; done; spend 429 ex$ex_n; }
yes tb-enforced until_ok 15 exhaust || { logs agent-router 25; redis-cli --scan | sed 's/^/    key /'; }
for i in 1 2 3; do yes tb-alice-$i spend 200 alice; done
yes tb-alice-over-budget spend 429 alice
yes tb-bob-unaffected spend 200 bob
yes tb-30-tokens-counted sh -c 'for k in $(redis-cli --scan | grep alice); do redis-cli get $k; done | grep -x 30'
redis-cli shutdown nosave >/dev/null 2>&1; sleep 2
no tb-fails-closed chat 200 local-test carol
yes tb-stops service agent_router onestop
yes tb-nothing-left until_ok 15 gone 'bin/(envoy|aigw)'
redis >/dev/null; service agent_router onestart >/dev/null 2>&1; until_ok 90 chat 200 local-test again >/dev/null
pkill -9 -f '^/usr/local/bin/aigw run'; yes tb-killed-takes-children until_ok 15 gone '^/usr/local/bin/envoy'
service agent_router onestop >/dev/null 2>&1

redis-cli shutdown nosave >/dev/null 2>&1; kill $BE
# The patched packages' own tests, compiled on the build host.
U='TestHealthProbeAddress|TestStartDoesNotHidePanic|TestOfflineClient|Host'
# On a failure show what each failed test printed, not only the last lines.
# go test gives its programs a limit of ten minutes; some tests ask for it.
unit() { yes unit-$1 $D/unit-$1.test -test.v -test.timeout 10m -test.run "$2" ||
	awk '/^=== RUN/ && $3 !~ /\// {t = ""} {t = t "    | " $0 "\n"} /^--- FAIL/ {printf "%s", t} /^--- / {t = ""} /^(panic|fatal error):/ {p = 1} p' $W/out | cut -c1-400 | tail -80
	n=$(grep -c '^--- PASS' $W/out); k=$(grep -c '^--- SKIP' $W/out); echo "    $n passed, $k skipped"; [ "$n" -gt 0 ] || fail "unit-$1 ran nothing"; }
for p in eg ar; do
	for t in file kube config; do unit $p-$t "$U"; done
	unit $p-host 'TestHostRateLimit|TestSds|PrivateModes|TestRunEnvoyCleanExit'
done
unit ar-aigw 'SeedForRun|_setEncryptionSeeds|_gatewayDuration|RateLimit|seedNotOnCommandLine'
unit ar-extension 'StandaloneListeners|Regexes|IsLoopbackAddress'
c=$(find / -xdev -name '*.core' 2>/dev/null); [ -z "$c" ] && pass no-core-files || fail "no-core-files: $c"
if dmesg | grep -E 'exited on signal' | grep -E 'envoy|aigw' | grep -v 'signal 9' >$W/out; then fail no-crashes; sed 's/^/    /' $W/out; else pass no-crashes; fi
echo "ENVOY_GUEST pass=$npass fail=$nfail"; [ $nfail = 0 ]
