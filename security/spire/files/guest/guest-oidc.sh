#!/bin/sh
#
# Guest qualification of SPIRE's OIDC discovery provider (rc.d/spire_oidc).
# Run as root in a DISPOSABLE 5BSD guest: it installs the package, adds users,
# jails and an /etc/hosts line.
#
# Inputs, in $D (default /root/vm-extra.d): pkg-static, spire.pkg.
# The guest needs python3.12 (standard library only) and base openssl(1).
#
# The tokens are verified by the program below, not by SPIRE: it finds the keys
# from the token's issuer over TLS, as an outside system would, and checks the
# signature with openssl(1).  Every check has a control that must go the other
# way ("control-" or the refusal next to it).  A refusal counts only with the
# expected reason.
#
# One line per check: PASS or FAIL.  Exits 1 if anything failed.

D=${1:-/root/vm-extra.d}
W=$(mktemp -d /tmp/oidc-guest.XXXXXX) || exit 1
chmod 0755 "$W"
npass=0 nfail=0
pass() { npass=$((npass + 1)); echo "PASS $*"; }
fail() { nfail=$((nfail + 1)); echo "FAIL $*"; }
yes() { n=$1; shift; if "$@" >"$W/out" 2>&1; then pass "$n"; else fail "$n"; tail -15 "$W/out" | cut -c1-400 | sed 's/^/    /'; fi; }
no() { n=$1; shift; if "$@" >"$W/out" 2>&1; then fail "$n (it succeeded)"; tail -5 "$W/out" | cut -c1-400 | sed 's/^/    /'; else pass "$n"; fi; }
# says NAME TEXT cmd...: cmd fails and prints TEXT.
# refused NAME REASON cmd...: the verifier refuses for that reason.
refused() { n=$1 r=$2; shift 2; says "$n" "refused: $r" "$@"; }
says() {
	n=$1 r=$2; shift 2
	if "$@" >"$W/out" 2>&1; then fail "$n (it succeeded)"
	elif grep -qF -- "$r" "$W/out"; then pass "$n ($r)"
	else fail "$n (not for the reason \"$r\")"; tail -5 "$W/out" | cut -c1-400 | sed 's/^/    /'; fi
}
until_ok() { t=$1; shift; while ! "$@" >"$W/until" 2>&1; do t=$((t - 1)); [ "$t" -gt 0 ] || { cat "$W/until"; return 1; }; sleep 1; done; }
as() { u=$1; shift; su -m "$u" -c "$*"; }
finish() { rm -rf "$W"; echo "OIDC_GUEST pass=$npass fail=$nfail"; [ "$nfail" = 0 ]; exit; }
stop_early() { fail "$1"; tail -40 /var/log/messages | cut -c1-300 | sed 's/^/    /'; echo "stopped early"; finish; }

B=/usr/local/bin
ETC=/usr/local/etc/spire
SRV=/var/run/spire/server/private/api.sock
AGT=/var/run/spire/agent/public/api.sock
HOST=oidc.example.org
ISS=https://$HOST:8443
AUD=api://AzureADTokenExchange
TD=spiffe://example.org
srv() { "$B/spire-server" "$@" -socketPath "$SRV"; }

cat > "$W/jwt.py" <<'P'
import base64, http.client, json, socket, ssl, subprocess, sys, tempfile, time, urllib.error, urllib.request

def b64d(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
def b64e(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def refuse(why): print("refused: " + why, file=sys.stderr); sys.exit(1)
def split(tok):
    h, p, s = tok.split(".")
    return json.loads(b64d(h)), json.loads(b64d(p)), b64d(s), (h + "." + p).encode()

def der(tag, body):
    n = len(body)
    l = bytes([n]) if n < 128 else (lambda x: bytes([128 + len(x)]) + x)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + l + body
def der_int(b):
    b = b.lstrip(b"\0") or b"\0"
    return der(2, (b"\0" if b[0] & 128 else b"") + b)
def pem(jwk):
    rsa = der(0x30, der_int(b64d(jwk["n"])) + der_int(b64d(jwk["e"])))
    alg = der(0x30, bytes.fromhex("06092a864886f70d010101") + b"\x05\x00")
    body = base64.encodebytes(der(0x30, alg + der(3, b"\0" + rsa))).decode()
    return "-----BEGIN PUBLIC KEY-----\n" + body + "-----END PUBLIC KEY-----\n"

def get(url, ca, headers={}):
    ctx = ssl.create_default_context(cafile=ca)
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
    try:
        with op.open(urllib.request.Request(url, headers=headers), timeout=10) as r: return r.read()
    except urllib.error.HTTPError as e: refuse("status %d %s" % (e.code, e.read()[:200]))
    except urllib.error.URLError as e:
        refuse(("certificate " if isinstance(e.reason, ssl.SSLCertVerificationError) else "connect ") + str(e.reason))

def get_unix(path, url, headers):
    c = http.client.HTTPConnection("unix"); c.sock = socket.socket(socket.AF_UNIX); c.sock.connect(path)
    c.putrequest("GET", url, skip_host=True)
    for k, v in headers.items(): c.putheader(k, v)
    c.endheaders(); r = c.getresponse(); b = r.read()
    if r.status != 200: refuse("status %d %s" % (r.status, b[:200]))
    return b

def verify(tok, issuer, aud, ca, keyfile):
    head, claims, sig, signed = split(tok)
    if head.get("alg") != "RS256": refuse("alg %s" % head.get("alg"))
    if claims.get("iss") != issuer: refuse("iss %s" % claims.get("iss"))
    if keyfile: jwks = json.load(open(keyfile))
    else:
        doc = json.loads(get(issuer + "/.well-known/openid-configuration", ca))
        if doc["issuer"] != issuer: refuse("document issuer %s" % doc["issuer"])
        jwks = json.loads(get(doc["jwks_uri"], ca))
    keys = [k for k in jwks["keys"] if k.get("kid") == head.get("kid")]
    if len(keys) != 1: refuse("kid %s" % head.get("kid"))
    k = keys[0]
    if (k.get("kty"), k.get("alg"), k.get("use")) != ("RSA", "RS256", "sig"): refuse("key %s" % k)
    with tempfile.TemporaryDirectory() as d:
        for n, b in (("k", pem(k).encode()), ("s", sig), ("m", signed)): open(d + "/" + n, "wb").write(b)
        r = subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-verify", d + "/k", "-signature", d + "/s", d + "/m"], capture_output=True, text=True)
    if r.returncode != 0 or "Verified OK" not in r.stdout: refuse("signature " + (r.stdout + r.stderr).strip()[:200])
    a = claims.get("aud"); a = a if isinstance(a, list) else [a]
    if aud not in a: refuse("aud %s" % a)
    now = time.time()
    if not isinstance(claims.get("exp"), (int, float)) or now >= claims["exp"]: refuse("exp")
    if claims.get("iat", now + 1e9) > now + 60: refuse("iat")
    print("ok sub=%s kid=%s" % (claims["sub"], head["kid"]))

cmd, a = sys.argv[1], sys.argv[2:]
tok = lambda f: open(f).read().strip()
if cmd == "verify": verify(tok(a[0]), a[1], a[2], a[3], a[4] if len(a) > 4 else None)
elif cmd == "header": print(split(tok(a[0]))[0].get(a[1], ""))
elif cmd == "claims": print(split(tok(a[0]))[1].get(a[1], ""))
elif cmd == "tamper":     # another subject, the old signature
    h, p, s = tok(a[0]).split("."); c = json.loads(b64d(p)); c["sub"] = a[1]
    print(".".join((h, b64e(json.dumps(c).encode()), s)))
elif cmd == "unsigned":
    h, p, s = tok(a[0]).split("."); print(".".join((b64e(b'{"alg":"none","typ":"JWT"}'), p, "")))
elif cmd == "resign":     # the same header and claims, signed by the key in a[1]
    h, p, s = tok(a[0]).split("."); m = (h + "." + p).encode()
    r = subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-sign", a[1]], input=m, capture_output=True, check=True)
    print(".".join((h, p, b64e(r.stdout))))
elif cmd == "get": sys.stdout.buffer.write(get(a[0], a[1], dict(x.split("=", 1) for x in a[2:])))
elif cmd == "getunix": sys.stdout.buffer.write(get_unix(a[0], a[1], dict(x.split("=", 1) for x in a[2:])))
elif cmd == "document":   # FILE ISSUER JWKS_URI
    d = json.load(open(a[0])); print(d)
    sys.exit(0 if d["issuer"] == a[1] and d["jwks_uri"] == a[2] and "RS256" in d["id_token_signing_alg_values_supported"] and "id_token" in d["response_types_supported"] else 1)
elif cmd == "keysig":     # every key is fit for Entra
    k = json.load(open(a[0]))["keys"]; print(k)
    sys.exit(0 if k and all((x.get("kty"), x.get("alg"), x.get("use")) == ("RSA", "RS256", "sig") for x in k) else 1)
elif cmd == "nouse":      # RSA keys, none with "use"
    k = json.load(open(a[0]))["keys"]; print(k)
    sys.exit(0 if k and all(x.get("alg") == "RS256" and "use" not in x for x in k) else 1)
elif cmd == "haskid":
    k = [x["kid"] for x in json.load(open(a[0]))["keys"]]; print(k); sys.exit(0 if a[1] in k else 1)
else: sys.exit("jwt.py: " + cmd)
P
py() { python3.12 -I "$W/jwt.py" "$@"; }

# Fetch a token as a workload: token USER OUTFILE AUDIENCE SPIFFE-ID
extract() { grep -oE 'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+' "$1" | head -1; }
token() {
	as "$1" "$B/spire-agent api fetch jwt -socketPath $AGT -timeout 10s -audience $3 -spiffeID $4" > "$2.raw" 2>&1
	extract "$2.raw" > "$2"; [ -s "$2" ] || { cat "$2.raw"; return 1; }
}
# The same from a jail named $1, two shells below the jail's first process.
jtoken() {
	jail -c name="$1" path=/ command=/usr/bin/su -m "$2" -c "/bin/sh -c '/bin/sh -c \"$B/spire-agent api fetch jwt -socketPath $AGT -timeout 10s -audience $4 -spiffeID $5; :\"; :'" > "$3.raw" 2>&1
	extract "$3.raw" > "$3"; [ -s "$3" ] || { cat "$3.raw"; return 1; }
}
keys() { py get "$ISS/keys" "$W/ca.pem" > "$W/keys.json"; }
published() { keys && py haskid "$W/keys.json" "$1"; }
unpublished() { keys && ! py haskid "$W/keys.json" "$1" && grep -q kid "$W/keys.json"; }
fits() { keys && py keysig "$W/keys.json"; }
child() { cat /var/run/spire/spire_oidc.child.pid; }
alive() { p=$(child) && kill -0 "$p"; }

echo "== package"
uname -v
yes package-installs "$D/pkg-static" add "$D/spire.pkg"
yes user-spireoidc id spireoidc
own_uid() { u=$(id -u spireoidc) && [ "$u" != 0 ] && [ "$u" != "$(id -u spire)" ] && [ "$u" != "$(id -u spireagent)" ]; }
yes spireoidc-is-its-own-uid own_uid
yes tls-directory-private sh -c "[ \"\$(stat -f '%Su:%Sg %Lp' $ETC/oidc)\" = 'root:spireoidc 750' ]"
mv $ETC/oidc-discovery-provider.conf "$W/conf.default"
no start-refused-without-config service spire_oidc onestart
cp "$W/conf.default" $ETC/oidc-discovery-provider.conf
for u in spire spireagent root; do
	sysrc -q spire_oidc_user=$u >/dev/null
	service spire_oidc onestart > "$W/o" 2>&1; st=$?
	if [ $st != 0 ] && grep -q "must not be $u" "$W/o"; then pass "refuses-to-run-as-$u"; else fail "refuses-to-run-as-$u"; cat "$W/o"; service spire_oidc onestop; fi
done
sysrc -qx spire_oidc_user >/dev/null

echo "== certificates"
echo "127.0.0.1 $HOST" >> /etc/hosts
(cd "$W" && openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=guest test CA" -keyout ca.key -out ca.pem &&
    openssl req -newkey rsa:2048 -nodes -subj "/CN=$HOST" -keyout tls.key -out tls.csr &&
    printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$HOST" > ext &&
    openssl x509 -req -in tls.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 2 -extfile ext -out tls.crt &&
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=another CA" -keyout other.key -out other.pem) > "$W/ssl.log" 2>&1 ||
    { cat "$W/ssl.log"; stop_early certificates; }
install -o root -g spireoidc -m 0644 "$W/tls.crt" $ETC/oidc/tls.crt
install -o root -g spireoidc -m 0640 "$W/tls.key" $ETC/oidc/tls.key

echo "== server and agent, first with the sample's keys"
pw useradd wl1 -u 2001 -d /nonexistent -s /bin/sh
pw useradd wl2 -u 2002 -d /nonexistent -s /bin/sh
service spire_server onestart >/dev/null 2>&1
until_ok 60 srv healthcheck && pass server-healthy || stop_early server-healthy
srv jwt mint -spiffeID $TD/x -audience "$AUD" 2>/dev/null | grep -oE 'eyJ[^[:space:]]*' > "$W/es256"
# The settings this port documents are needed: without them, ES256 and no iss.
[ "$(py header "$W/es256" alg)" = ES256 ] && [ -z "$(py claims "$W/es256" iss)" ] && pass control-default-is-es256-without-iss || fail control-default-is-es256-without-iss
service spire_server onestop >/dev/null 2>&1
sed "s|^server {|server {\\
    jwt_issuer = \"$ISS\"\\
    jwt_key_type = \"rsa-2048\"|" $ETC/server.conf.sample > $ETC/server.conf
yes server-starts-with-issuer service spire_server onestart
until_ok 60 srv healthcheck && pass server-healthy-again || stop_early server-healthy-again
# An existing server changes the key type at the next key.
authority() { sed -n 's/.*Authority ID: //p' "$1" | head -1; }
rotate() { srv localauthority jwt prepare > "$W/prep" 2>&1 && NEW=$(authority "$W/prep") && [ -n "$NEW" ]; }
rotate && srv localauthority jwt activate -authorityID "$NEW" >/dev/null 2>&1
srv jwt mint -spiffeID $TD/x -audience "$AUD" 2>/dev/null | grep -oE 'eyJ[^[:space:]]*' > "$W/rs256"
[ "$(py header "$W/rs256" alg)" = RS256 ] && [ "$(py claims "$W/rs256" iss)" = "$ISS" ] && pass rs256-and-iss-after-new-key || fail rs256-and-iss-after-new-key
# Remove the EC key, so that every published key is RSA from here on.
OLD=$(py header "$W/es256" kid)
yes old-ec-key-revoked sh -c "$B/spire-server localauthority jwt taint -authorityID $OLD -socketPath $SRV && $B/spire-server localauthority jwt revoke -authorityID $OLD -socketPath $SRV"

srv bundle show > $ETC/bootstrap.crt
TOKEN=$(srv token generate -spiffeID $TD/node | awk '/^Token:/ {print $2}')
sed -e '/WorkloadAttestor "unix"/,/^    }/ s/plugin_data {/plugin_data {\
            jailed_callers = "qualify"/' $ETC/agent.conf.sample > $ETC/agent.conf
sysrc -q spire_agent_flags="-joinToken $TOKEN" >/dev/null
service spire_agent onestart >/dev/null 2>&1
until_ok 60 $B/spire-agent healthcheck -socketPath $AGT && pass agent-healthy || stop_early agent-healthy
entry() { srv entry create -parentID $TD/node "$@"; }
ID1=$TD/agent/reviewer
yes entry-workload entry -spiffeID $ID1 -selector unix:uid:2001
yes entry-short-lived entry -spiffeID $TD/short -selector unix:uid:2001 -jwtSVIDTTL 20

echo "== provider"
conf() { # conf USE-FIELD
	cat > $ETC/oidc-discovery-provider.conf <<C
log_level = "INFO"
domains = ["$HOST"]
jwt_issuer = "$ISS"
jwks_uri = "$ISS/keys"
set_key_use = $1
serving_cert_file {
    cert_file_path = "$ETC/oidc/tls.crt"
    key_file_path = "$ETC/oidc/tls.key"
    addr = "127.0.0.1:8443"
}
workload_api {
    socket_path = "$AGT"
    trust_domain = "example.org"
    poll_interval = "2s"
}
C
}
conf true
yes provider-starts service spire_oidc onestart
doc() { py get "$ISS/.well-known/openid-configuration" "$W/ca.pem" > "$W/doc.json"; }
until_ok 30 doc && pass discovery-over-tls || stop_early discovery-over-tls
sleep 5
refused control-no-keys-without-an-entry "status 500" keys
yes entry-provider entry -spiffeID $TD/oidc-discovery-provider -selector "unix:uid:$(id -u spireoidc)"
until_ok 60 keys && pass keys-over-tls || stop_early keys-over-tls
yes document-names-the-issuer py document "$W/doc.json" "$ISS" "$ISS/keys"
says control-document-of-another-issuer "$ISS" py document "$W/doc.json" https://other.example "$ISS/keys"
refused tls-refused-with-another-ca certificate py get "$ISS/keys" "$W/other.pem"
refused tls-refused-for-another-name certificate py get "https://localhost:8443/keys" "$W/ca.pem"
refused unknown-host-refused "status 400" py get "$ISS/.well-known/openid-configuration" "$W/ca.pem" Host=evil.example
refused unknown-forwarded-host-refused "status 400" py get "$ISS/.well-known/openid-configuration" "$W/ca.pem" X-Forwarded-Host=evil.example
until_ok 30 fits && pass keys-are-rs256-with-use-sig || { fail keys-are-rs256-with-use-sig; cat "$W/until"; }

echo "== account and listeners"
PPID_=$(child); alive || stop_early provider-is-alive
runs_as() { [ "$(ps -o uid= -p "$1" | tr -d ' ')" = "$(id -u "$2")" ]; }
yes runs-as-spireoidc runs_as "$PPID_" spireoidc
no control-not-spireagent runs_as "$PPID_" spireagent
# only_loopback PID: it listens on TCP, and only on loopback.
only_loopback() {
	sockstat -46l -q | awk -v p="$1" '$3 == p {print $5, $6}' > "$W/l"; cat "$W/l"
	[ -s "$W/l" ] && ! grep -vE ' (127\.0\.0\.1|\[?::1\]?):' "$W/l"
}
running() { pgrep -f "^$B/oidc-discovery-provider"; }
yes control-process-is-found running
yes listens-on-loopback-only only_loopback "$PPID_"
nc -l 0.0.0.0 8099 >/dev/null 2>&1 & NC=$!; sleep 1
says control-wildcard-listener-is-seen :8099 only_loopback "$NC"; kill "$NC"
yes control-spire-reaches-the-server-socket as spire "$B/spire-server entry show -socketPath $SRV"
no spireoidc-cannot-reach-the-server-socket as spireoidc "$B/spire-server entry show -socketPath $SRV"
yes control-spire-reads-server-keys as spire "cat /var/db/spire/server/keys.json >/dev/null"
no spireoidc-cannot-read-server-keys as spireoidc "cat /var/db/spire/server/keys.json"
yes control-spireagent-reads-agent-data as spireagent "ls /var/db/spire/agent"
no spireoidc-cannot-read-agent-data as spireoidc "ls /var/db/spire/agent"
yes control-spireoidc-reads-tls-key as spireoidc "cat $ETC/oidc/tls.key >/dev/null"
no others-cannot-read-tls-key as wl1 "cat $ETC/oidc/tls.key"

echo "== protection"
su -m spireoidc -c "/bin/sleep 600" & sleep 1
CPID=$(pgrep -u spireoidc -x sleep | head -1)
yes control-ktrace as spireoidc "ktrace -f /tmp/kt.$$ -p $CPID"
yes control-procstat-e as spireoidc "procstat -h -e $CPID | grep ="
no ktrace-refused as spireoidc "ktrace -f /tmp/kt.$$ -p $PPID_"
no procstat-e-refused as spireoidc "procstat -h -e $PPID_ | grep ="
yes truss-refused as spireoidc "timeout 5 truss -o /dev/null -p $PPID_ 2>&1 | grep -iE \"not permitted|denied\""
yes root-sees-it sh -c "procstat -h -e $PPID_ | grep ="
nocore() { procstat -h rlimit "$1" | grep -E 'coredumpsize +0 B +0 B'; }
yes no-core-limit nocore "$PPID_"
no control-core-limit-elsewhere nocore "$CPID"
kill "$CPID"
# The refusals come from the program's own setting: without it they are gone.
sysrc -q spire_oidc_env="SPIRE_5BSD_ALLOW_TRACE=1" >/dev/null
service spire_oidc onerestart >/dev/null 2>&1; until_ok 60 keys >/dev/null
yes control-ktrace-allowed-when-switched-off as spireoidc "ktrace -f /tmp/kt.$$ -p $(child)"
sysrc -qx spire_oidc_env >/dev/null
rm -f /tmp/kt.$$

echo "== use field"
conf false; service spire_oidc onerestart >/dev/null 2>&1; until_ok 60 keys >/dev/null
yes control-no-use-without-set_key_use py nouse "$W/keys.json"
conf true; service spire_oidc onerestart >/dev/null 2>&1
until_ok 60 fits && pass use-returns || fail use-returns

echo "== token"
v() { py verify "$1" "$ISS" "${2:-$AUD}" "$W/ca.pem" $3; }
until_ok 60 token wl1 "$W/t1" "$AUD" $ID1 && pass workload-gets-a-token || stop_early workload-gets-a-token
says unregistered-user-gets-none "no identity issued" token wl2 "$W/none" "$AUD" $ID1
yes token-verifies v "$W/t1"
[ "$(py claims "$W/t1" sub)" = $ID1 ] && pass subject-is-the-spiffe-id || fail subject-is-the-spiffe-id
refused wrong-audience-refused aud v "$W/t1" https://other.example
py tamper "$W/t1" $TD/admin > "$W/t"; refused changed-subject-refused signature v "$W/t"
py resign "$W/t1" "$W/other.key" > "$W/t"; refused foreign-signature-refused signature v "$W/t"
py unsigned "$W/t1" > "$W/t"; refused unsigned-refused alg v "$W/t"
refused es256-of-the-default-refused alg v "$W/es256"
if until_ok 60 token wl1 "$W/short" "$AUD" $TD/short; then
	yes control-short-token-verifies-before-exp v "$W/short"
	EXP=$(py claims "$W/short" exp); while [ "$(date +%s)" -le "$EXP" ]; do sleep 1; done
	refused expired-token-refused exp v "$W/short"
else
	fail short-lived-token
fi

echo "== publishing elsewhere"
PUB=/usr/local/share/examples/spire/oidc-publish.sh
cat > "$W/upload" <<U
#!/bin/sh
[ -e "$W/upload-fails" ] && exit 1
echo x >> "$W/uploads"; cp "\$1" "$W/up.doc"; cp "\$2" "$W/up.keys"
U
chmod 0755 "$W/upload"; : > "$W/uploads"
pub() { ca=$1 i=$2; shift 2; sh $PUB -c "$ca" -i "$i" -u "$ISS" -d "$W/pub" "$W/upload"; }
uploads() { [ "$(wc -l < "$W/uploads" | tr -d ' ')" = "$1" ]; }
says publish-refuses-another-ca "not fetched" pub "$W/other.pem" "$ISS"
says publish-refuses-another-issuer "not for issuer" pub "$W/ca.pem" https://other.example
says publish-refuses-plain-http "not an https URL" sh $PUB -c "$W/ca.pem" -i "$ISS" -u http://127.0.0.1:8443 -d "$W/pub"
touch "$W/upload-fails"; says publish-reports-a-failed-upload "will be tried again" pub "$W/ca.pem" "$ISS"; rm "$W/upload-fails"
[ ! -e "$W/pub/keys" ] && uploads 0 && pass nothing-published-so-far || fail nothing-published-so-far
yes publish-after-the-failure pub "$W/ca.pem" "$ISS"
yes publish-uploaded-once uploads 1
yes publish-unchanged pub "$W/ca.pem" "$ISS"
yes unchanged-is-not-uploaded-again uploads 1
yes token-verifies-with-the-published-copy v "$W/t1" "$AUD" "$W/up.keys"

echo "== key rotation"
cp "$W/up.keys" "$W/before.keys"; K1=$(py header "$W/t1" kid)
rotate && pass new-key-prepared || fail new-key-prepared
K2=$NEW
until_ok 60 published "$K2" && pass new-key-published-before-use || fail new-key-published-before-use
yes publish-new-key pub "$W/ca.pem" "$ISS"
yes new-key-is-uploaded uploads 2
service spire_oidc onerestart >/dev/null 2>&1; until_ok 60 published "$K2" >/dev/null
yes publish-same-keys-again pub "$W/ca.pem" "$ISS"
yes key-order-is-no-change uploads 2
yes activate srv localauthority jwt activate -authorityID "$K2"
# Another audience, so that the agent's cache does not answer.
yes token-after-rotation token wl1 "$W/t2" https://second.example $ID1
[ -n "$K2" ] && [ "$(py header "$W/t2" kid)" = "$K2" ] && [ "$K1" != "$K2" ] && pass signed-with-the-new-key || fail signed-with-the-new-key
yes new-token-verifies v "$W/t2" https://second.example
yes new-token-verifies-with-the-copy v "$W/t2" https://second.example "$W/up.keys"
refused control-new-token-refused-with-old-keys kid v "$W/t2" https://second.example "$W/before.keys"
yes old-token-still-verifies v "$W/t1"
srv localauthority jwt taint -authorityID "$K1" >/dev/null 2>&1; srv localauthority jwt revoke -authorityID "$K1" >/dev/null 2>&1
until_ok 60 unpublished "$K1" && pass revoked-key-is-withdrawn || fail revoked-key-is-withdrawn
refused token-of-a-revoked-key-refused kid v "$W/t1"

echo "== agent session"
S=s-$(uuidgen); S2=s-$(uuidgen)
SID=$ID1/session/$S
yes session-entry entry -entryID "$S" -spiffeID "$SID" -selector "unix:jail:$S" -jwtSVIDIncludeJTI
yes session-entry-fixed-id entry -entryID "$S-fixed" -spiffeID $TD/agent/fixed -selector "unix:jail:$S"
until_ok 60 jtoken "$S" wl1 "$W/s1" "$AUD" "$SID" && pass session-token || fail session-token
yes session-token-verifies v "$W/s1"
[ "$(py claims "$W/s1" sub)" = "$SID" ] && pass session-id-in-the-subject || fail session-id-in-the-subject
says session-not-given-outside-its-jail "no identity issued" token wl1 "$W/none" "$AUD" "$SID"
says session-not-given-to-another-session "no identity issued" jtoken "$S2" wl1 "$W/none" "$AUD" "$SID"
yes session-again jtoken "$S" wl1 "$W/s2" "$AUD" "$SID"
J1=$(py claims "$W/s1" jti) J2=$(py claims "$W/s2" jti)
[ -n "$J1" ] && [ -n "$J2" ] && [ "$J1" != "$J2" ] && pass each-token-has-its-own-jti || fail "each-token-has-its-own-jti ($J1, $J2)"
[ -z "$(py claims "$W/t2" jti)" ] && pass control-no-jti-without-the-option || fail control-no-jti-without-the-option
until_ok 30 jtoken "$S" wl1 "$W/s3" "$AUD" $TD/agent/fixed && pass fixed-id-for-exact-matching || fail fixed-id-for-exact-matching
yes session-ends srv entry delete -entryID "$S"
ended() { ! jtoken "$S" wl1 "$W/none" "$AUD" "$SID" && grep "no identity issued" "$W/none.raw"; }
until_ok 60 ended && pass ended-session-gets-no-token || fail ended-session-gets-no-token
yes control-the-jail-still-gets-its-other-id jtoken "$S" wl1 "$W/s4" "$AUD" $TD/agent/fixed

echo "== a second tenant"
# Its own server, trust domain, keys and issuer; a provider with a path, on a
# unix socket, as behind a proxy.
ISSB=https://$HOST/tenant-b
T=$W/tenant-b; install -d -o spire -g spire -m 0700 "$T" "$T/data"
sed -e "s|/var/run/spire/server/private|$T|; s|/var/db/spire/server|$T/data|g; s|\"8081\"|\"8082\"|; s|example.org|tenant-b.example|" \
    -e "s|^server {|server {\\
    jwt_issuer = \"$ISSB\"\\
    jwt_key_type = \"rsa-2048\"|" $ETC/server.conf.sample > "$W/b-server.conf"
daemon -f -u spire -p "$W/b-server.pid" $B/spire-server run -config "$W/b-server.conf"
until_ok 60 $B/spire-server healthcheck -socketPath "$T/api.sock" && pass tenant-b-server || fail tenant-b-server
$B/spire-server bundle show -format spiffe -socketPath "$T/api.sock" > "$W/b-bundle.json"; chmod 0644 "$W/b-bundle.json"
$B/spire-server jwt mint -spiffeID spiffe://tenant-b.example/agent/reviewer -audience "$AUD" -socketPath "$T/api.sock" 2>/dev/null | grep -oE 'eyJ[^[:space:]]*' > "$W/tb"
BS=/var/run/spire/oidc/tenant-b.sock
cat > "$W/b-oidc.conf" <<C
domains = ["$HOST"]
jwt_issuer = "$ISSB"
jwks_uri = "$ISSB/keys"
server_path_prefix = "/tenant-b"
set_key_use = true
listen_socket_path = "$BS"
file { path = "$W/b-bundle.json" }
C
daemon -f -u spireoidc -p "$W/b-oidc.pid" $B/oidc-discovery-provider -config "$W/b-oidc.conf"
bget() { py getunix $BS "$@"; }
bkeys() { bget /tenant-b/keys "Host=$HOST" > "$W/b.keys"; }
until_ok 30 bkeys && pass tenant-b-keys || fail tenant-b-keys
bget /tenant-b/.well-known/openid-configuration "Host=$HOST" > "$W/b.doc"
yes tenant-b-document py document "$W/b.doc" "$ISSB" "$ISSB/keys"
refused tenant-b-wrong-host-refused "status 400" bget /tenant-b/.well-known/openid-configuration Host=evil.example
refused tenant-b-only-below-its-path "status 404" bget /keys "Host=$HOST"
yes tenant-b-token-verifies py verify "$W/tb" "$ISSB" "$AUD" "$W/ca.pem" "$W/b.keys"
keys
refused tenant-b-token-refused-with-tenant-a-keys kid py verify "$W/tb" "$ISSB" "$AUD" "$W/ca.pem" "$W/keys.json"
refused tenant-b-token-refused-as-tenant-a iss v "$W/tb"
refused tenant-a-token-refused-with-tenant-b-keys kid v "$W/t2" https://second.example "$W/b.keys"
yes control-others-can-connect as wl1 "python3.12 -I $W/jwt.py getunix $BS /tenant-b/keys Host=$HOST"
no others-cannot-replace-the-socket as wl1 "rm -f $BS"
kill "$(cat "$W/b-oidc.pid")" "$(cat "$W/b-server.pid")" 2>/dev/null

echo "== killed and restarted"
P0=$(child); kill -9 "$P0"
newpid() { alive && [ "$(child)" != "$P0" ]; }
until_ok 30 newpid && pass restarted-after-kill || fail restarted-after-kill
until_ok 60 token wl1 "$W/t3" https://third.example $ID1 && until_ok 60 v "$W/t3" https://third.example && pass verifies-after-restart || { fail verifies-after-restart; cat "$W/until"; }
# Its source gone: the keys it has stay; a new start has none until it returns.
service spire_agent onestop >/dev/null 2>&1; sleep 6
yes keys-survive-an-agent-outage keys
service spire_oidc onerestart >/dev/null 2>&1; until_ok 30 doc >/dev/null; sleep 5
refused control-no-keys-after-restart-without-agent "status 500" keys
service spire_agent onestart >/dev/null 2>&1
until_ok 60 keys && pass keys-return-with-the-agent || fail keys-return-with-the-agent
yes provider-stops service spire_oidc onestop
sleep 7
no stopped-stays-stopped running
refused control-nothing-answers-when-stopped connect keys
service spire_agent onestop >/dev/null 2>&1; service spire_server onestop >/dev/null 2>&1
finish
