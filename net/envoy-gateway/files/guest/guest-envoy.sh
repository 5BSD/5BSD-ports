#!/bin/sh
# Envoy, Envoy Gateway, the rate-limit service and Agent Router in a disposable guest.
# $D: pkg-static, envoy.pkg, envoy-ratelimit.pkg, envoy-gateway.pkg, agent-router.pkg, redis.pkg, backend.py, req.py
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
yes envoy-loopback loop 9901 10000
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
print(json.dumps({"admin": {"address": sa(9901)}, "static_resources": {
    "listeners": [lis("tls", "127.0.0.1", 10443, "tcp", True), lis("v6", "::1", 10006, "tcp"), lis("uds", "127.0.0.1", 10001, "uds"), lis("down", "127.0.0.1", 10002, "down")],
    "clusters": [clu("tcp", sa(8080)), clu("uds", {"pipe": {"path": "SOCK"}}), clu("down", sa(9))]}}))
P
sed -i '' "s|SOCK|$W/s/http.sock|" $C/envoy.yaml
yes envoy-second-config service envoy onestart
yes envoy-tls until_ok 20 req 200 https://localhost:10443/tls -c $W/c.pem
yes envoy-ipv6 req 200 'http://[::1]:10006/v6'
yes envoy-unix-upstream req 200 http://127.0.0.1:10001/uds
yes envoy-dead-upstream-503 req 503 http://127.0.0.1:10002/
yes envoy-stats sh -c "python3.12 $D/req.py 200 http://127.0.0.1:9901/server_info | grep LIVE"
yes envoy-stops service envoy onestop
yes envoy-gone until_ok 10 gone '^/usr/local/bin/envoy '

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
yes ar-loopback loop 18000 18002 19000 19001 1064 1061 9856
yes ar-wildcard until_ok 15 wildcard 1975 19003
yes ar-state-private private /var/db/agent-router
yes ar-metrics sh -c "python3.12 -c 'import urllib.request as u; print(u.urlopen(\"http://127.0.0.1:1064/metrics\").read().decode())' | grep gen_ai"
no ar-seed-not-in-args sh -c "ps -axww -o command | grep -v grep | grep $S1"
yes ar-stops service agent_router onestop
yes ar-nothing-left until_ok 15 gone 'bin/(envoy|aigw)'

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
for p in eg ar; do
	for t in file kube config; do
		yes unit-$p-$t $D/unit-$p-$t.test -test.v -test.run "$U"
		n=$(grep -c '^--- PASS' $W/out); k=$(grep -c '^--- SKIP' $W/out); echo "    $n passed, $k skipped"; [ "$n" -gt 0 ] || fail "unit-$p-$t ran nothing"
	done
done
c=$(find / -xdev -name '*.core' 2>/dev/null); [ -z "$c" ] && pass no-core-files || fail "no-core-files: $c"
if dmesg | grep -E 'exited on signal' | grep -E 'envoy|aigw' | grep -v 'signal 9' >$W/out; then fail no-crashes; sed 's/^/    /' $W/out; else pass no-crashes; fi
echo "ENVOY_GUEST pass=$npass fail=$nfail"; [ $nfail = 0 ]
