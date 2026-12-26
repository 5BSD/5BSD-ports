#!/bin/sh
# Keycloak as the sign-in and token server for people and for agents acting for
# them, in a DISPOSABLE 5BSD guest.  Runs as root, without network or browser.
#
# $D (default /root/vm-extra.d) holds pkg-static, helpers kcflow.py, kcsetup.py
# and spiffe_standin.py, and the .pkg files of keycloak,
# postgresql18-server, spire and everything they depend on.
# The guest needs python3.12, 8 GB of memory and 8 GB of free disk.
#
# A running agent has two SPIFFE IDs, both held by the session's
# proxy account and never by the agent's own:
#   spiffe://PREFIX/agent/NAME               fixed: the only one Keycloak knows
#   spiffe://PREFIX/agent/NAME/session/SID   ours: for our gateways and records
# The proxy step (kcflow.py exchange) records session, person and token jti
# together.  That record and the list of ended sessions are STAND-INS for
# agentidpd's record and feed.
#
# Where a tenant's agents get their SPIFFE identity is configuration, nothing
# else: SPIFFE_A and SPIFFE_B are "spire" or "standin".  Tenant A uses SPIRE
# when its package brings the OIDC discovery provider.  A stand-in is labelled
# STAND-IN, and so is the customer's sign-in system: a second Keycloak realm in
# place of Okta or Entra, which are outside 5BSD.
D=${1:-/root/vm-extra.d}; W=$(mktemp -d /tmp/keycloak.XXXXXX); chmod 711 $W
npass=0 nfail=0
pass() { npass=$((npass+1)); echo "PASS $*"; }
fail() { nfail=$((nfail+1)); echo "FAIL $*"; }
show() { tail -${1:-15} $W/out | cut -c1-600 | sed 's/^/    /'; }
yes() { local n=$1; shift; if "$@" >$W/out 2>&1; then pass "$n"; return 0; fi; fail "$n"; show; return 1; }
no() { local n=$1; shift; if "$@" >$W/out 2>&1; then fail "$n (it succeeded)"; show 5; else pass "$n"; fi; }
until_ok() { local t=$1; shift; while ! "$@" >$W/u 2>&1; do t=$((t-1)); [ $t -gt 0 ] || { cat $W/u; return 1; }; sleep 1; done; }
finish() { echo "KEYCLOAK_GUEST pass=$npass fail=$nfail"; [ $nfail = 0 ] && [ $npass -gt 0 ]; exit; }
# A step that everything after it needs.
need() { yes "$@" || { echo "    stopping: nothing after this can work"; tail -40 /var/log/keycloak/keycloak.out 2>/dev/null | cut -c1-400 | sed 's/^/    /'; finish; }; }

KH=/usr/local/share/java/keycloak
export JAVA_HOME=/usr/local/openjdk25 KC_BASE=https://localhost:8443 KC_CA=$W/ca.pem HOME=$W PATH=$PATH:/usr/local/bin
flow() { python3.12 -I $D/kcflow.py "$@"; }
# refused REGEX STEP...: the server answered, and refused for this reason.
refused() { local r=$1; shift; flow --refused "$r" "$@"; }
kc() { kcadm "$@" --config $W/kcadm.config; }
random() { openssl rand -hex 24; }
LO='(\[?::ffff:)?127\.0\.0\.1\]?|\[?::1\]?'
listens() { sockstat -46l -q | awk '$5 ~ /^tcp/ {print $1, $6}'; }

echo "== packages"
# Adding a package whose dependency is still missing fails: repeat while that helps.
left=$(ls $D/*.pkg)
while [ -n "$left" ]; do
	next=
	for p in $left; do $D/pkg-static add $p >$W/add 2>&1 || { $D/pkg-static info -e $($D/pkg-static query -F $p %n) || next="$next $p"; }; done
	[ "$next" != "$left" ] || break; left=$next
done
[ -z "$left" ] && pass packages-install || { fail "packages-install:$left"; tail -5 $W/add; }
for p in keycloak openjdk25 postgresql18-server; do need package-$p $D/pkg-static info -e $p; done
if [ -x /usr/local/bin/oidc-discovery-provider ]; then : ${SPIFFE_A:=spire}; fi
: ${SPIFFE_A:=standin} ${SPIFFE_B:=standin}
: ${PREFIX_A:=tenant-a.test} ${PREFIX_B:=tenant-b.test}	# a trust domain, or one with a path
echo "tenant-a gets agent identities from: $SPIFFE_A"; echo "tenant-b gets agent identities from: $SPIFFE_B"

echo "== certificates and secrets"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=guest CA" -addext basicConstraints=critical,CA:TRUE -keyout $W/ca.key -out $W/ca.pem 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj /CN=localhost -keyout $W/tls.key -out $W/tls.csr 2>/dev/null
printf 'subjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n' > $W/ext
openssl x509 -req -in $W/tls.csr -CA $W/ca.pem -CAkey $W/ca.key -CAcreateserial -days 2 -extfile $W/ext -out $W/tls.pem 2>/dev/null
chmod 644 $W/ca.pem $W/tls.pem
need tls-files openssl verify -CAfile $W/ca.pem $W/tls.pem
DBPW=$(random) ADMINPW=$(random)
(umask 077; printf '{' > $W/pw.json; s=
for u in alice bob carol dave scim broker; do p=$(random); echo $p > $W/pw.$u; printf '%s"%s":"%s"' "$s" $u $p; s=,; done >> $W/pw.json; echo '}' >> $W/pw.json)

echo "== PostgreSQL"
sysrc postgresql_enable=YES postgresql_initdb_flags="--encoding=utf-8 --lc-collate=C --auth-local=peer --auth-host=scram-sha-256" >/dev/null
need db-initdb service postgresql initdb
need db-starts service postgresql start
db() { (cd / && su -m postgres -c "psql -v ON_ERROR_STOP=1 -At $*"); }
need db-role until_ok 30 db -c "'select 1'"
printf "CREATE ROLE keycloak LOGIN PASSWORD '%s';\nCREATE DATABASE keycloak OWNER keycloak;\n" $DBPW > $W/sql
need db-create db < $W/sql; rm $W/sql
yes db-password env PGPASSWORD=$DBPW psql -h 127.0.0.1 -U keycloak -c 'select 1' keycloak
no db-wrong-password env PGPASSWORD=wrong psql -h 127.0.0.1 -U keycloak -c 'select 1' keycloak

echo "== the installed port"
C=$KH/conf/keycloak.conf
kcsh() { (cd / && su -m keycloak -c "timeout 240 $KH/bin/kc.sh $*"); }
yes sample-installed cmp $C.sample $C
yes conf-private sh -c "[ \"\$(stat -f '%Su %Lp' $C)\" = 'keycloak 640' ]"
yes others-read-public-files su -m nobody -c "cat $KH/conf/README.md"
no conf-unreadable-by-others su -m nobody -c "cat $C"
# The sample has no database, certificate or host name: production mode must refuse it, and say why.
if kcsh start >$W/out 2>&1; then fail needs-config; elif grep -qiE 'hostname|https|certificate' $W/out; then pass needs-config; show 3; else fail "needs-config (another reason)"; show; fi

echo "== configure and start"
install -d -o root -g keycloak -m 750 /usr/local/etc/keycloak-tls
install -o root -g keycloak -m 640 $W/tls.key /usr/local/etc/keycloak-tls/tls.key
install -m 644 $W/tls.pem $W/ca.pem /usr/local/etc/keycloak-tls/
cat >> $C <<K
db=postgres
db-url-host=127.0.0.1
db-username=keycloak
db-password=$DBPW
hostname=$KC_BASE
https-certificate-file=/usr/local/etc/keycloak-tls/tls.pem
https-certificate-key-file=/usr/local/etc/keycloak-tls/tls.key
truststore-paths=/usr/local/etc/keycloak-tls/ca.pem
health-enabled=true
features=spiffe,token-exchange-delegation,parameterized-scopes
K
(umask 077; printf 'KC_BOOTSTRAP_ADMIN_USERNAME=bootstrap\nKC_BOOTSTRAP_ADMIN_PASSWORD=%s\n' $ADMINPW > /root/keycloak.env)
# start_refused TEXT COMMAND...: the command fails and says TEXT.
start_refused() { r=$1; shift; "$@" > $W/refused 2>&1; e=$?; cat $W/refused; [ $e != 0 ] && grep -qF -- "$r" $W/refused; }
sysrc keycloak_enable=YES keycloak_env_file=/root/keycloak.evn >/dev/null
for c in start build; do
	yes $c-refuses-missing-env-file start_refused 'cannot read keycloak_env_file: /root/keycloak.evn' service keycloak $c
done
no refused-is-not-running pgrep -u keycloak .
sysrc keycloak_env_file=/root/keycloak.env >/dev/null
ready() { flow get https://localhost:9000/health/ready; }
S=$(date +%s)
need keycloak-starts service keycloak start
need keycloak-ready until_ok 420 ready
echo "    ready after $(($(date +%s) - S)) s, build included; resident KB: $(ps -axo rss,user,comm | awk '$2=="keycloak" && $3=="java" {print $1}')"
yes account sh -c "[ \"\$(ps -axo user,comm | awk '\$2==\"java\" {print \$1}' | sort -u)\" = keycloak ]"
listens | grep ^keycloak > $W/l; cat $W/l | sed 's/^/    /'
for p in 8443 9000 7800; do yes listens-$p grep -qE " ($LO):$p\$" $W/l; done
no only-loopback grep -vE " ($LO):" $W/l
no plain-http grep -E ':8080$' $W/l
secret_in_ps() { ps -axwwo command | grep -F -e $DBPW -e $ADMINPW | grep -v 'grep -F'; }
no no-secret-in-arguments secret_in_ps
yes log-directory sh -c "[ \"\$(stat -f '%Su %Sg %Lp' /var/log/keycloak)\" = 'root keycloak 750' ]"
yes run-directory sh -c "[ \"\$(stat -f '%Su %Sg %Lp' /var/run/keycloak)\" = 'root wheel 755' ]"
no log-private su -m nobody -c 'cat /var/log/keycloak/keycloak.out'
# The order at boot.  MySQL is not installed: a script that only provides the name stands in for it, last in the list.
mkdir $W/rc.d; printf '#!/bin/sh\n# PROVIDE: mysql\n# REQUIRE: LOGIN\n' > $W/rc.d/mysql-server
rcorder /etc/rc.d/* /usr/local/etc/rc.d/* $W/rc.d/mysql-server 2>/dev/null > $W/order
after() { awk -v d="/$1\$" '$0 ~ d {p=NR} /\/keycloak$/ {k=NR} END {print "line", p, "and keycloak", k; exit !(p && k > p)}' $W/order; }
yes starts-after-postgresql after postgresql
yes starts-after-mysql after mysql-server

echo "== SPIFFE issuers"
SAPI=/var/run/spire/server/private/api.sock AAPI=/var/run/spire/agent/public/api.sock PIDS=
standin() { # TENANT PORT
	python3.12 -I $D/spiffe_standin.py keygen $W/$1.spiffe.key
	python3.12 -I $D/spiffe_standin.py serve $W/$1.spiffe.key $2 $W/tls.pem $W/tls.key >$W/$1.spiffe.log 2>&1 & PIDS="$PIDS $!"
}
spire() { # TRUST_DOMAIN PORT
	E=/usr/local/etc/spire
	sed -i '' -e "s/example\.org/$1/g" $E/server.conf $E/agent.conf
	sed -i '' -e "s,^    # default_jwt_svid_ttl = .*,    jwt_issuer = \"https://localhost:$2\"\\
    jwt_key_type = \"rsa-2048\"," $E/server.conf
	service spire_server onestart && until_ok 60 spire-server healthcheck -socketPath $SAPI || return 1
	spire-server bundle show -socketPath $SAPI > $E/bootstrap.crt
	t=$(spire-server token generate -socketPath $SAPI -spiffeID spiffe://$1/node | awk '/^Token:/ {print $2}')
	sysrc spire_agent_flags="-joinToken $t" >/dev/null
	service spire_agent onestart && until_ok 60 test -S $AAPI || return 1
	sysrc -x spire_agent_flags >/dev/null
	entry spiffe://$1/oidc spireoidc 300 || return 1
	install -d -o root -g spireoidc -m 750 $E/oidc
	install -o root -g spireoidc -m 640 $W/tls.key $E/oidc/tls.key && install -m 644 $W/tls.pem $E/oidc/tls.crt || return 1
	cat > $E/oidc-discovery-provider.conf <<K
log_level = "INFO"
domains = ["localhost"]
set_key_use = true
serving_cert_file {
    cert_file_path = "$E/oidc/tls.crt"
    key_file_path = "$E/oidc/tls.key"
    addr = "127.0.0.1:$2"
}
workload_api {
    socket_path = "$AAPI"
    trust_domain = "$1"
}
K
	service spire_oidc onestart
}
entry() { spire-server entry create -socketPath $SAPI -parentID spiffe://${PREFIX_A%%/*}/node -spiffeID $1 -selector unix:uid:$(id -u $2) -jwtSVIDTTL $3; }
[ $SPIFFE_A = spire ] && need spire-tenant-a spire ${PREFIX_A%%/*} 8444 || standin tenant-a 8444
[ $SPIFFE_B = spire ] && { echo "one SPIRE server serves one trust domain: tenant-b stays a STAND-IN here"; SPIFFE_B=standin; }
standin tenant-b 8445
for p in 8444 8445; do
	need spiffe-keys-$p until_ok 60 flow get https://localhost:$p/keys; cp $W/u $W/keys
	yes spiffe-keys-$p-usable grep -qE '"use": *"(sig|jwt-svid)"' $W/keys
	no spiffe-keys-$p-private grep -E '"(d|p|q)":' $W/keys
done

# identity TENANT ACCOUNT PATH TTL: PATH is an identity of the tenant, given to that account.
# svid TENANT ACCOUNT PATH AUDIENCE TTL FILE: that account fetches a fresh JWT-SVID.
prefix() { [ $1 = tenant-a ] && echo $PREFIX_A || echo $PREFIX_B; }
src() { [ $1 = tenant-a ] && echo $SPIFFE_A || echo $SPIFFE_B; }
id_url() { echo spiffe://$(prefix $1)/$2; }
identity() {
	[ $(src $1) = standin ] && return 0
	id $2 >/dev/null 2>&1 || pw useradd $2 -d /nonexistent -s /bin/sh || return 1
	entry $(id_url $1 $3) $2 $4
}
fetch_svid() { su -m $1 -c "spire-agent api fetch jwt -socketPath $AAPI -audience $2 -spiffeID $3"; }
svid() {
	rm -f $6
	if [ $(src $1) = standin ]; then python3.12 -I $D/spiffe_standin.py mint $W/$1.spiffe.key $(id_url $1 $3) $4 $5 > $6
	else until_ok 30 fetch_svid $2 $4 $(id_url $1 $3) && grep -oE 'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+' $W/u | head -1 > $6; fi
	[ -s $6 ] && chmod 600 $6
}

echo "== tenants, from one template"
keytool=$JAVA_HOME/bin/keytool
$keytool -importcert -noprompt -alias ca -file $W/ca.pem -keystore $W/ca.p12 -storetype PKCS12 -storepass notsecret >/dev/null 2>&1
need kcadm-truststore kc config truststore --trustpass notsecret $W/ca.p12
no kcadm-wrong-password env KC_CLI_PASSWORD=wrong kcadm config credentials --server $KC_BASE --realm master --user bootstrap --config $W/kcadm.config
need kcadm-login env KC_CLI_PASSWORD=$ADMINPW kcadm config credentials --server $KC_BASE --realm master --user bootstrap --config $W/kcadm.config
# id COLLECTION REALM QUERY: the id of the one object found.
id_of() { kc get $1 -r $2 -q "$3" --fields id --format csv --noquotes | tr -d '\r'; }
uid_of() { kc get users -r $1 -q username=$2 -q exact=true --fields id --format csv --noquotes; }
setup() { python3.12 -I $D/kcsetup.py "$@"; }
tenant() { # NAME BUNDLE_PORT
	(umask 077; setup tenant $1 $(prefix $1) https://localhost:$2/keys $(id_url $1 gateway) $KC_BASE $W/pw.json > $W/t.json)
	kc create realms -f $W/t.json || return 1
	api=$(id_of clients $1 clientId=demo-api) perm=$(id_of clients $1 clientId=admin-permissions)
	role=$(kc get roles/agent -r $1 --fields id --format csv --noquotes)
	group=$(id_of groups $1 search=agent-users)
	[ -n "$api" ] && [ -n "$perm" ] && [ -n "$role" ] && [ -n "$group" ] || { echo "ids: $api $perm $role $group"; return 1; }
	# Whoever has the scope demo-api-access may get tokens for the API, if the person may use it.
	scope=$(kc create client-scopes -r $1 -s name=demo-api-access -s protocol=openid-connect -i) || return 1
	kc get clients/$api/roles/use -r $1 | sed -e '1s/^/[/' -e '$s/$/]/' > $W/r.json
	kc create client-scopes/$scope/scope-mappings/clients/$api -r $1 -f $W/r.json || return 1
	# Agents may act for the members of agent-users, and for nobody else.
	kc create clients/$perm/authz/resource-server/policy/role -r $1 -b "{\"name\":\"agents\",\"logic\":\"POSITIVE\",\"roles\":[{\"id\":\"$role\",\"required\":true}]}" || return 1
	kc create clients/$perm/authz/resource-server/permission/scope -r $1 -b "{\"name\":\"agents act for agent-users\",\"resourceType\":\"Groups\",\"resources\":[\"$group\"],\"scopes\":[\"delegate-members\"],\"policies\":[\"agents\"]}" || return 1
	identity $1 gw-${1#tenant-} gateway 300
}
need tenant-a tenant tenant-a 8444
need tenant-b tenant tenant-b 8445
iss() { echo $KC_BASE/realms/$1; }
# new_agent TENANT NAME: onboard an agent, once.  Its client is agent-NAME.
new_agent() {
	setup agent agent-$2 $(id_url $1 agent/$2) > $W/s.json
	kc create clients -r $1 -f $W/s.json && kc add-roles -r $1 --uusername service-account-agent-$2 --rolename agent
}
# session TENANT KEY AGENT [TTL]: start a session of AGENT.  Its proxy account gets both identities.
# Keycloak is not told.  KEY names the files here, nothing else.
session() {
	sid=s$(openssl rand -hex 8); echo $sid > $W/$2.sid; echo $3 > $W/$2.agent
	identity $1 px-$2 agent/$3 ${4:-300} && identity $1 px-$2 agent/$3/session/$sid 300
}
agent() { echo agent-$(cat $W/$1.agent); }
sid() { cat $W/$1.sid; }
mysvid() { svid $1 px-$2 agent/$(cat $W/$2.agent) $(iss $1) ${3:-300} $W/$2.svid; }
session_svid() { svid $1 px-$2 agent/$(cat $W/$2.agent)/session/$(sid $2) ${3:-session-record.test} 300 $W/$2.own; }
gwsvid() { svid $1 gw-${1#tenant-} gateway $(iss $1) 300 $W/$1.gw; }
# act_for TENANT KEY PERSON_TOKENS [REGEX]: the proxy proves the agent twice, exchanges and records.
RECORD=$W/record; ENDED=$W/ended; : > $RECORD; : > $ENDED
actor() { mysvid $1 $2 && flow actor $1 $(agent $2) $W/$2.actor --svid $W/$2.svid; }
act_for() {
	actor $1 $2 && mysvid $1 $2 && session_svid $1 $2 || return 1
	flow ${4:+--refused "$4"} exchange $1 $(agent $2) $W/$2.tok --svid $W/$2.svid --subject $W/$3 --actor $W/$2.actor --session-svid $W/$2.own --record ${REC:-$RECORD}
}
# ours TENANT KEY [REGEX]: our gateway's check, token and session.
ours() { flow ${3:+--refused "$3"} check $1 $W/$2.tok --agent $(agent $2) --session $(sid $2) --record $RECORD --ended $ENDED; }
active() { gwsvid $1 && flow ${3:+--refused "$3"} introspect $1 demo-api $W/$2 --svid $W/$1.gw; }
login() { local t=$1 u=$2 a=$3 o=$4; shift 4; flow login $t launcher $u $W/$o --password-file $W/pw.$u --scope "openid delegation:client:$(agent $a)" "$@"; }

echo "== a person starts an agent"
for a in helper mailer brief; do need agent-$a new_agent tenant-a $a; done
need session-1 session tenant-a s1 helper
need session-2 session tenant-a s2 helper
need session-other-agent session tenant-a o1 mailer
echo "    agent $(agent s1): sessions $(sid s1) and $(sid s2)"
need login-alice login tenant-a alice s1 alice --may-act yes; cp $W/out $W/consent; show 3
yes consent-names-the-agent grep -q "consent page:.*act on your behalf.*$(agent s1)\|consent page:.*$(agent s1) to act on your behalf" $W/consent
yes agent-login actor tenant-a s1
need agent-acts-for-alice act_for tenant-a s1 alice; show 1
ALICE=$(uid_of tenant-a alice)
yes gateway-allows flow check tenant-a $W/s1.tok --agent $(agent s1) --person $ALICE
yes token-is-active active tenant-a s1.tok
yes gateway-knows-the-session ours tenant-a s1

echo "== two sessions of one agent"
need login-alice-2 login tenant-a alice s2 alice2 --may-act yes
need session-2-acts act_for tenant-a s2 alice2; show 1
need session-1-acts act_for tenant-a s1 alice
yes same-to-keycloak-but-for-the-jti flow compare $W/s1.tok $W/s2.tok
yes record-says-session-1 ours tenant-a s1
yes record-says-session-2 ours tenant-a s2
yes record-tells-them-apart flow --refused 'another session' check tenant-a $W/s1.tok --record $RECORD --session $(sid s2)
: > $W/empty
yes unrecorded-token-refused flow --refused 'in the record 0 times' check tenant-a $W/s1.tok --record $W/empty
# Keycloak's own log names the same jti, and no session.
logged() { kc get events -r tenant-a -q type=TOKEN_EXCHANGE -q max=50 > $W/events && grep -qF "$(flow jti $W/s1.tok)" $W/events && grep -qF "$(flow jti $W/s2.tok)" $W/events; }
yes keycloak-log-has-both-jtis logged
no keycloak-log-names-no-session grep -F -e "$(sid s1)" -e "$(sid s2)" $W/events
rm -f $W/s2.tok; REC=$W/none/record
no no-record-no-token act_for tenant-a s2 alice2
yes no-record-no-token-file test ! -e $W/s2.tok
REC=
yes with-record-again act_for tenant-a s2 alice2
# The session's identity is good, but not for Keycloak.
yes session-identity-fetched session_svid tenant-a s1 $(iss tenant-a)
yes session-identity-refused refused '^4[0-9][0-9]' actor tenant-a $(agent s1) $W/x --svid $W/s1.own
yes fixed-identity-accepted actor tenant-a s1
if [ $SPIFFE_A = spire ]; then
	pw useradd agentown -d /nonexistent -s /bin/sh
	denied() { fetch_svid $1 $(iss tenant-a) $(id_url tenant-a agent/helper) >$W/den 2>&1 && return 1; cat $W/den; grep -qi 'no identity issued' $W/den; }
	yes agents-own-account-gets-no-identity denied agentown
	yes other-agents-proxy-gets-no-helper-identity denied px-o1
else echo "NOTE who may hold an identity is not tested with the STAND-IN: it attests nobody"; fi

echo "== refusals"
E4='^4[0-9][0-9]'
printf wrong > $W/pw.bad
no login-wrong-password flow login tenant-a launcher alice $W/x --password-file $W/pw.bad
yes login-wrong-password-reason refused 'sign-in refused' login tenant-a launcher alice $W/x --password-file $W/pw.bad
yes login-declined refused access_denied login tenant-a launcher alice $W/x --password-file $W/pw.alice --scope "openid delegation:client:$(agent s1)" --decline
# An identity its issuer vouches for, but whose agent was never onboarded in Keycloak.
need ghost-session session tenant-a ghost ghost
yes ghost-svid mysvid tenant-a ghost
yes unknown-agent refused "$E4" actor tenant-a $(agent ghost) $W/x --svid $W/ghost.svid
yes unknown-agent-as-helper refused "$E4" actor tenant-a $(agent s1) $W/x --svid $W/ghost.svid
yes wrong-audience-svid svid tenant-a px-s1 agent/helper https://elsewhere.test 300 $W/aud.svid
yes wrong-audience refused "$E4" actor tenant-a $(agent s1) $W/x --svid $W/aud.svid
yes good-audience-svid mysvid tenant-a s1
# A signature by a key that is not the trust domain's; same claims as the accepted ones.
python3.12 -I $D/spiffe_standin.py keygen $W/forged.key
python3.12 -I $D/spiffe_standin.py mint $W/forged.key $(id_url tenant-a agent/helper) $(iss tenant-a) 300 $(python3.12 -I -c 'import base64,json,sys; h=open(sys.argv[1]).read().split(".")[0]; print(json.loads(base64.urlsafe_b64decode(h+"=="))["kid"])' $W/s1.svid) > $W/forged.svid
yes forged-svid refused "$E4" actor tenant-a $(agent s1) $W/x --svid $W/forged.svid
yes good-svid-still-accepted actor tenant-a s1
# The same SVID, accepted while valid and refused afterwards.
need session-short session tenant-a s3 brief 20
yes short-svid mysvid tenant-a s3 20
yes short-svid-accepted flow actor tenant-a $(agent s3) $W/x --svid $W/s3.svid
flow wait_expiry $W/s3.svid
yes expired-svid refused "$E4" actor tenant-a $(agent s3) $W/x --svid $W/s3.svid

need relogin-alice login tenant-a alice s1 alice --may-act yes
yes other-agent-cannot-use-alices-token act_for tenant-a o1 alice "$E4"
yes actor-other actor tenant-a o1; yes svid-1 mysvid tenant-a s1
yes another-agents-actor-token refused "$E4" exchange tenant-a $(agent s1) $W/x --svid $W/s1.svid --subject $W/alice --actor $W/o1.actor
yes no-actor-token refused "$E4" exchange tenant-a $(agent s1) $W/x --svid $W/s1.svid --subject $W/alice
yes token-of-s1-still-works act_for tenant-a s1 alice
yes KNOWN-LIMIT-same-agent-other-session act_for tenant-a s2 alice
echo "    Keycloak binds the person's token to the agent, not to the session: the launcher must give it to one proxy only"
yes the-record-names-the-session-that-asked ours tenant-a s2
yes gateway-other-agent refused 'another agent' check tenant-a $W/s1.tok --agent $(agent o1)
yes gateway-tampered refused 'bad signature' check tenant-a $W/s1.tok --tamper
yes gateway-person-token-alone refused 'wrong audience' check tenant-a $W/alice
yes agent-token-alone refused 'wrong audience' check tenant-a $W/s1.actor
yes wrong-resource refused "$E4" exchange tenant-a $(agent s1) $W/x --svid $W/s1.svid --subject $W/alice --actor $W/s1.actor --audience realm-management

echo "== an agent may act only for the people it is allowed to"
BOB=$(uid_of tenant-a bob) GROUP=$(id_of groups tenant-a search=agent-users)
yes bob-not-permitted login tenant-a bob s1 bob --may-act no
yes bob-exchange-refused act_for tenant-a s1 bob "$E4"
yes bob-joins kc update users/$BOB/groups/$GROUP -r tenant-a -s realm=tenant-a -s userId=$BOB -s groupId=$GROUP -n
yes bob-permitted login tenant-a bob s1 bob --may-act yes
yes agent-acts-for-bob act_for tenant-a s1 bob
yes bob-refresh-keeps-permission flow refresh tenant-a launcher $W/bob --may-act yes
yes bob-leaves kc delete users/$BOB/groups/$GROUP -r tenant-a
yes bob-refresh-loses-permission flow refresh tenant-a launcher $W/bob --may-act no
yes bob-exchange-refused-again act_for tenant-a s1 bob "$E4"

echo "== rotation of the log"
L=/var/log/keycloak/keycloak.out NC=/usr/local/etc/newsyslog.conf.d/keycloak.conf
yes rotation-installed cmp $NC.sample $NC
yes rotation-is-in-the-system-configuration sh -c "newsyslog -nv | grep -F $L"
procs() { cat /var/run/keycloak/keycloak.pid; pgrep -U keycloak -x java; }
# A refused sign-in leaves a line in the log.
logline() { refused 'sign-in refused' login tenant-a launcher alice $W/x --password-file $W/pw.bad; }
lines() { grep -c LOGIN_ERROR $1; }
yes log-gets-lines-before logline
yes log-has-lines-before until_ok 10 grep -q LOGIN_ERROR $L
procs > $W/procs; I=$(stat -f %i $L)
yes rotates newsyslog -F -f $NC
yes rotated-file-kept sh -c "ls -l $L.0*"
yes new-log-file sh -c "[ \$(stat -f %i $L) != $I ]"
yes new-log-is-private sh -c "[ \"\$(stat -f '%Su %Sg %Lp' $L)\" = 'root keycloak 640' ]"
no new-log-has-no-old-lines grep LOGIN_ERROR $L
yes log-gets-lines-after logline
yes new-log-has-new-lines until_ok 10 grep -q LOGIN_ERROR $L
procs > $W/procs2; yes rotation-restarts-nothing cmp $W/procs $W/procs2

echo "== another tenant"
need b-agent new_agent tenant-b helper
need b-session session tenant-b b1 helper
need b-login login tenant-b alice b1 alice-b --may-act yes
yes b-agent-acts act_for tenant-b b1 alice-b
yes b-gateway-allows flow check tenant-b $W/b1.tok --agent $(agent b1)
yes a-token-at-b refused 'unknown signing key|wrong issuer' check tenant-b $W/s1.tok
yes a-identity-for-b svid tenant-a px-s1 agent/helper $(iss tenant-b) 300 $W/cross.svid
yes a-identity-at-b refused "$E4" actor tenant-b $(agent b1) $W/x --svid $W/cross.svid
yes b-svid mysvid tenant-b b1; yes b-actor flow actor tenant-b $(agent b1) $W/b1.actor --svid $W/b1.svid
yes alice-fresh login tenant-a alice s1 alice --may-act yes
yes a-person-at-b refused "$E4" exchange tenant-b $(agent b1) $W/x --svid $W/b1.svid --subject $W/alice --actor $W/b1.actor

echo "== a session ends"
yes end-login-1 login tenant-a alice s1 alice --may-act yes
yes end-login-2 login tenant-a alice s2 alice2 --may-act yes
yes end-s1-acts act_for tenant-a s1 alice; yes end-s2-acts act_for tenant-a s2 alice2
yes s2-allowed-before ours tenant-a s2
sid s2 >> $ENDED; echo "    session $(sid s2) ended (the list is a STAND-IN for agentidpd's feed)"
yes s2-refused-by-our-gateway ours tenant-a s2 'the session has ended'
yes s1-goes-on ours tenant-a s1
yes KNOWN-LIMIT-keycloak-keeps-the-token-active active tenant-a s2.tok
echo "    Keycloak cannot end one session of an agent; the gateway must check the session"

echo "== an agent is removed"
yes other-login login tenant-a alice o1 alice3 --may-act yes
yes other-acts act_for tenant-a o1 alice3
yes other-token-active active tenant-a o1.tok
yes other-removed kc delete clients/$(id_of clients tenant-a clientId=$(agent o1)) -r tenant-a
yes other-token-dead active tenant-a o1.tok 'not active'
yes other-token-had-not-expired flow check tenant-a $W/o1.tok
yes other-svid mysvid tenant-a o1
yes other-agent-refused refused "$E4" actor tenant-a $(agent o1) $W/x --svid $W/o1.svid

echo "== the person is disabled"
need alice-again login tenant-a alice s1 alice --may-act yes
need alice-agent act_for tenant-a s1 alice
yes alice-token-active active tenant-a s1.tok
yes alice-disabled kc update users/$ALICE -r tenant-a -s enabled=false
yes alice-token-dead-at-once active tenant-a s1.tok 'not active'
cp $W/s1.tok $W/held.tok
yes offline-check-still-passes flow check tenant-a $W/held.tok --agent $(agent s1); echo "    a gateway that does not introspect allows this token until it expires"
yes alice-exchange-refused act_for tenant-a s1 alice "$E4"
yes alice-refresh-refused refused "$E4" refresh tenant-a launcher $W/alice
yes alice-login-refused refused 'sign-in refused' login tenant-a launcher alice $W/x --password-file $W/pw.alice
flow wait_expiry $W/held.tok
yes offline-check-refuses-after-expiry refused expired check tenant-a $W/held.tok
yes alice-enabled kc update users/$ALICE -r tenant-a -s enabled=true
yes alice-back login tenant-a alice s1 alice --may-act yes

echo "== a customer's own sign-in system (STAND-IN for Okta or Entra)"
(umask 077; setup customer customer tenant-a $KC_BASE $W/pw.json > $W/t.json; setup broker tenant-a $(iss customer) $W/pw.json > $W/b.json)
need customer kc create realms -f $W/t.json
for i in 0 1; do python3.12 -I -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1]))[int(sys.argv[2])]))' $W/b.json $i > $W/b$i.json; done; chmod 600 $W/b0.json
need broker kc create identity-provider/instances -r tenant-a -f $W/b0.json
need broker-group-mapper kc create identity-provider/instances/corp/mappers -r tenant-a -f $W/b1.json
CAROL=$(uid_of customer carol)
yes carol-login login tenant-a carol s1 carol --idp corp --may-act yes
yes agent-acts-for-carol act_for tenant-a s1 carol
yes dave-has-no-group login tenant-a dave s1 dave --idp corp --may-act no
yes dave-exchange-refused act_for tenant-a s1 dave "$E4"
yes carol-disabled-by-customer kc update users/$CAROL -r customer -s enabled=false
yes carol-customer-login-refused refused 'sign-in refused' login tenant-a launcher carol $W/x --idp corp --password-file $W/pw.carol
yes KNOWN-LIMIT-carol-still-refreshes flow refresh tenant-a launcher $W/carol --may-act yes
echo "    Keycloak does not ask the customer's system again; SCIM or back-channel logout must tell it:"
yes carol-agent-still-acts act_for tenant-a s1 carol
yes carol-token-active active tenant-a s1.tok
yes scim-deactivates-carol flow scim tenant-a carol false --passwords $W/pw.json
yes carol-token-dead active tenant-a s1.tok 'not active'
yes carol-token-had-not-expired flow check tenant-a $W/s1.tok
yes carol-refresh-refused refused "$E4" refresh tenant-a launcher $W/carol
yes carol-exchange-refused act_for tenant-a s1 carol "$E4"
yes scim-activates-carol flow scim tenant-a carol true --passwords $W/pw.json
yes carol-enabled-by-customer kc update users/$CAROL -r customer -s enabled=true
yes carol-login-2 login tenant-a carol s1 carol --idp corp --may-act yes
yes carol-refresh-works flow refresh tenant-a launcher $W/carol --may-act yes
yes customer-ends-carols-session kc create users/$CAROL/logout -r customer -s realm=customer -s user=$CAROL
yes back-channel-logout-ended-ours until_ok 10 refused "$E4" refresh tenant-a launcher $W/carol

echo "== failure and restart"
need before-restart login tenant-a alice s1 alice --may-act yes
J=$(pgrep -U keycloak -x java); kill -9 $J
no down-is-down ready
S=$(date +%s)
need restarted-by-daemon until_ok 420 ready
echo "    back after $(($(date +%s) - S)) s"
no another-process sh -c "[ \"\$(pgrep -U keycloak -x java)\" = '$J' ]"
yes session-survived flow refresh tenant-a launcher $W/alice --may-act yes
yes agent-acts-after-restart act_for tenant-a s1 alice
service postgresql stop >/dev/null 2>&1
no no-tokens-without-database flow refresh tenant-a launcher $W/alice
service postgresql start >/dev/null 2>&1
again() { login tenant-a alice s1 alice --may-act yes && act_for tenant-a s1 alice; }
yes recovers-with-database until_ok 60 again

echo "== the temporary administrator"
(umask 077; OPPW=$(random); echo $OPPW > $W/pw.operator
printf '{"username":"operator","enabled":true,"email":"operator@guest.test","emailVerified":true,"firstName":"Op","lastName":"Erator","credentials":[{"type":"password","value":"%s","temporary":false}]}' $OPPW > $W/op.json)
yes operator-created kc create users -r master -f $W/op.json
yes operator-role kc add-roles -r master --uusername operator --rolename admin
yes operator-login env KC_CLI_PASSWORD=$(cat $W/pw.operator) kcadm config credentials --server $KC_BASE --realm master --user operator --config $W/kcadm.config
yes bootstrap-deleted kc delete users/$(uid_of master bootstrap) -r master
no bootstrap-gone env KC_CLI_PASSWORD=$ADMINPW kcadm config credentials --server $KC_BASE --realm master --user bootstrap --config $W/kcadm2.config
sysrc -x keycloak_env_file >/dev/null; rm /root/keycloak.env

echo "== start and stop, on the host and in a jail"
# The jail has the system's programs, and Keycloak's files and settings of its own.
R=/kcjail; mkdir $R; JK=$R$KH
for d in bin sbin lib libexec usr; do mkdir $R/$d; mount -t nullfs -o ro /$d $R/$d || fail "jail-mount-$d"; done
mkdir -p $R/dev $R/tmp $R/root $R/var/run $R/var/log $R/var/db $W/kcj; chmod 1777 $R/tmp
cp -Rp /etc $R/etc; cp -Rp $KH/ $W/kcj/; mount -t nullfs $W/kcj $JK || fail jail-mount-keycloak
cp $C.sample $JK/conf/keycloak.conf; chown keycloak:keycloak $JK/conf/keycloak.conf
sysrc -R $R -x postgresql_enable >/dev/null 2>&1
sysrc -R $R keycloak_enable=YES keycloak_flags="start-dev --http-port=8180 --http-management-port=9100" >/dev/null
need jail-created jail -c name=kcjail path=$R host.hostname=kcjail ip4=inherit ip6=inherit mount.devfs persist
JP="fetch -qo /dev/null http://127.0.0.1:8180/realms/master"
need jail-keycloak-starts jexec kcjail service keycloak start
yes jail-keycloak-ready until_ok 420 $JP || { tail -40 $R/var/log/keycloak/keycloak.out | cut -c1-400 | sed 's/^/    /'; finish; }
hostjava() { pgrep -j none -U keycloak -x java; }
jailjava() { pgrep -j kcjail -U keycloak -x java; }
JH=$(hostjava) JJ=$(jailjava); echo "    java on the host: $JH, in the jail: $JJ"
yes one-server-in-each-place sh -c "[ $(echo $JH | wc -w) = 1 ] && [ $(echo $JJ | wc -w) = 1 ]"
# Another command of the same account that has Keycloak's path among its arguments, as "service keycloak build" has.
(cd / && exec su -m keycloak -c "exec sh -c 'sleep 900; :' $KH/bin/other") >/dev/null 2>&1 &
other() { pgrep -j none -U keycloak -f 'sleep 900; :'; }
need other-command until_ok 10 other
yes host-supervisor-runs pgrep -j none -f 'daemon: keycloak'
yes host-stops service keycloak stop
no host-server-gone hostjava
no host-supervisor-gone pgrep -j none -f 'daemon: keycloak'
yes jail-server-untouched sh -c "[ '$(jailjava)' = '$JJ' ]"
yes jail-server-answers $JP
yes other-command-untouched other
no host-stop-again-says-so service keycloak stop
yes jail-server-still-untouched sh -c "[ '$(jailjava)' = '$JJ' ]"
need host-starts-again service keycloak start
need host-ready-again until_ok 420 ready
JH=$(hostjava)
yes jail-stops jexec kcjail service keycloak stop
no jail-server-gone jailjava
yes host-server-untouched sh -c "[ '$(hostjava)' = '$JH' ]"
yes host-server-answers ready
yes host-stops-at-last service keycloak stop
no stopped hostjava
for p in $(other); do kill $p; done
jail -r kcjail; umount $R/dev 2>/dev/null; umount $JK; for d in bin sbin lib libexec usr; do umount $R/$d; done
kill $PIDS 2>/dev/null
finish
