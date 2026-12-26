#!/bin/sh
# Envoy asking Open Policy Agent, in a disposable guest.
# $D: pkg-static, envoy.pkg, opa-envoy-plugin.pkg, backend.py, req.py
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
for p in envoy opa-envoy-plugin; do yes install-$p $D/pkg-static add $D/$p.pkg; done
mkdir -m 755 $W/s; python3.12 $D/backend.py $W/backend.log $W/s/http.sock >/dev/null 2>&1 & BE=$!
O=/usr/local/etc/opa-envoy-plugin; C=/usr/local/etc/envoy; U=http://127.0.0.1:10000
yes sample-config-installed cmp $O/config.yaml.sample $O/config.yaml
rm $O/config.yaml; no needs-config service opa_envoy onestart
# A copy that the service cannot read must be reported, not accepted in silence.
install -o root -g wheel -m 0600 $O/config.yaml.sample $O/config.yaml
no unreadable-config-refused service opa_envoy onestart
grep -q 'cannot read' $W/out && pass unreadable-config-named || fail unreadable-config-named
no unreadable-config-starts-nothing pgrep -f bin/opa-envoy-plugin
install -o root -g opa -m 0640 $O/config.yaml.sample $O/config.yaml
python3.12 - $C/envoy.yaml.sample > $C/envoy.yaml <<'P'
import sys
s = open(sys.argv[1]).read(); a = "                http_filters:\n"; assert s.count(a) == 1
s = s.replace(a, a + '''                  - name: envoy.filters.http.ext_authz
                    typed_config:
                      "@type": type.googleapis.com/envoy.extensions.filters.http.ext_authz.v3.ExtAuthz
                      transport_api_version: V3
                      failure_mode_allow: false
                      with_request_body: {max_request_bytes: 8192, allow_partial_message: false}
                      grpc_service: {envoy_grpc: {cluster_name: opa}, timeout: 2s}
''')
print(s + '''    - name: opa
      type: STATIC
      connect_timeout: 1s
      typed_extension_protocol_options:
        envoy.extensions.upstreams.http.v3.HttpProtocolOptions:
          "@type": type.googleapis.com/envoy.extensions.upstreams.http.v3.HttpProtocolOptions
          explicit_http_config: {http2_protocol_options: {}}
      load_assignment:
        cluster_name: opa
        endpoints:
          - lb_endpoints:
              - endpoint: {address: {socket_address: {address: 127.0.0.1, port_value: 9191}}}
''')
P
# back NAME COMMAND CHECK...: kill the server; daemon(8) must bring another one that passes CHECK.
back() { n=$1 c=$2; shift 2; p=$(pgrep -f "^$c" | head -1); [ -n "$p" ] && kill -9 $p; until_ok 30 "$@" && q=$(pgrep -f "^$c" | head -1) && [ -n "$p" ] && [ -n "$q" ] && [ "$p" != "$q" ] && pass "$n" || fail "$n ($p -> $q)"; }
# After "service stop", no longer than the restart delay may bring it back.
stays_gone() { sleep 7; ! pgrep -f "^$1" >/dev/null; }
yes envoy-starts service envoy onestart
yes refused-without-opa until_ok 20 req 403 $U/public
yes opa-starts service opa_envoy onestart
yes opa-healthy until_ok 30 req 200 'http://127.0.0.1:8182/health?plugins' || logs opa_envoy
yes refused-without-policy req 403 $U/public
[ ! -s $W/backend.log ] && pass nothing-reached-backend || fail nothing-reached-backend
cat > $O/policies/agent.rego <<'R'
package envoy.authz
import input.attributes.request.http as http
default allow := false
allow if { http.method == "GET"; http.path == "/public" }
allow if { http.headers["x-agent"] == "reader"; http.method == "GET"; startswith(http.path, "/docs/") }
allow := {"allowed": true, "headers": {"x-decided-by": "opa"}} if { http.method == "POST"; input.parsed_body.tool == "search" }
R
yes opa-restarts service opa_envoy onerestart
yes allows-public until_ok 30 req 200 $U/public
yes allows-agent-read req 200 $U/docs/a -H 'x-agent: reader'
yes refuses-other-agent req 403 $U/docs/a -H 'x-agent: other'
yes refuses-no-agent req 403 $U/docs/a
yes refuses-other-path req 403 $U/secret -H 'x-agent: reader'
yes allows-tool-in-body req 200 $U/tools -d '{"tool":"search"}'
yes refuses-tool-in-body req 403 $U/tools -d '{"tool":"delete"}'
if grep -qE '/secret' $W/backend.log; then fail refused-never-reached-backend; else pass refused-never-reached-backend; fi
yes account runs_as /usr/local/bin/opa-envoy-plugin opa
yes loopback loop 9191 8182
l=$(sockstat -46l -q -U opa 2>/dev/null; sockstat -46l -q | awk '$1 == "opa"'); if echo "$l" | grep -vE '127\.0\.0\.1:|^$' | grep -q .; then fail "only-loopback: $l"; else pass only-loopback; fi
back killed-comes-back '/usr/local/bin/opa-envoy-plugin run' req 200 $U/public
yes opa-stops service opa_envoy onestop
yes stays-stopped stays_gone '/usr/local/bin/opa-envoy-plugin run'
yes fails-closed req 403 $U/public
yes recovers-start service opa_envoy onestart
yes recovers until_ok 30 req 200 $U/public
service opa_envoy onestop >/dev/null 2>&1; service envoy onestop >/dev/null 2>&1; kill $BE
no nothing-left pgrep -f 'bin/(envoy|opa)'
echo "AUTHZ_GUEST pass=$npass fail=$nfail"; [ $nfail = 0 ]
