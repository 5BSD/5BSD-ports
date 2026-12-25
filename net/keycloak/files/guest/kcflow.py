"""One step of the sign-in, delegation and revocation flow against a Keycloak
server, with nothing but Python's standard library.

  kcflow.py [--refused REGEX] STEP ...

With --refused the step succeeds only if the server itself answered with an
error that matches REGEX: a timeout, a crash or a 5xx is a failure, so a broken
server never looks like a correct refusal.  KC_BASE is https://host:port, KC_CA
the CA file.  Tokens and passwords are read from and written to files.
"""
import argparse, base64, hashlib, html.parser, json, os, re, secrets, ssl, sys, time
from http import cookiejar
import urllib.error, urllib.parse, urllib.request

BASE = os.environ.get("KC_BASE", "")
REDIRECT = "http://127.0.0.1:18080/callback"
SPIFFE_ASSERTION = "urn:ietf:params:oauth:client-assertion-type:jwt-spiffe"
EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS = "urn:ietf:params:oauth:token-type:access_token"


class Refused(Exception): pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): return None


def unb64(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
def realm(r): return f"{BASE}/realms/{r}"
def endpoint(r, e): return f"{realm(r)}/protocol/openid-connect/{e}"
def read(p): return open(p).read().strip()


def write(path, obj):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f: json.dump(obj, f)


def opener(*extra):
    ctx = ssl.create_default_context(cafile=os.environ.get("KC_CA"))
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx),
                                       NoRedirect(), *extra)


def http(url, data=None, headers={}, method=None, op=None):
    body = urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data
    try: r = (op or opener()).open(urllib.request.Request(url, body, headers, method=method), timeout=60)
    except urllib.error.HTTPError as e: r = e
    text = r.read().decode("utf-8", "replace")
    if r.status >= 500: raise RuntimeError(f"{url}: {r.status} {text[:300]}")
    return r, text


def answer(url, data=None, headers={}, method=None):
    r, text = http(url, data, headers, method)
    if r.status >= 400: raise Refused(f"{r.status} {text[:500]}")
    return json.loads(text) if text else {}


def claims(token): return json.loads(unb64(token.split(".")[1]))


def verify(token, jwks, issuer, audience, now=None):
    """What a gateway does offline.  The order matters: no claim is read before the signature holds."""
    h, p, s = token.split(".")
    head = json.loads(unb64(h))
    if head.get("alg") != "RS256": raise Refused("algorithm not allowed")
    key = next((k for k in jwks["keys"] if k.get("kid") == head.get("kid") and k["kty"] == "RSA"), None)
    if not key: raise Refused("unknown signing key")
    n, e = (int.from_bytes(unb64(key[x]), "big") for x in "ne")
    size = (n.bit_length() + 7) // 8
    digest = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(f"{h}.{p}".encode()).digest()
    want = b"\x00\x01" + b"\xff" * (size - 3 - len(digest)) + b"\x00" + digest
    sig = unb64(s)
    if len(sig) != size or pow(int.from_bytes(sig, "big"), e, n).to_bytes(size, "big") != want: raise Refused("bad signature")
    c = json.loads(unb64(p))
    aud = c.get("aud", [])
    if c.get("iss") != issuer: raise Refused("wrong issuer")
    if audience not in ([aud] if isinstance(aud, str) else aud): raise Refused("wrong audience")
    if (time.time() if now is None else now) >= c["exp"]: raise Refused("expired")
    return c


def gateway(c, agent, person):
    """The rule OPA applies: a named agent, acting for a named person, who are not the same."""
    act = c.get("act") or {}
    if not str(act.get("client_id", "")).startswith("agent-"): raise Refused("no agent named in act")
    if c.get("azp") != act["client_id"] or c.get("sub") == act.get("sub"): raise Refused("act does not match the token")
    if agent and act["client_id"] != agent: raise Refused("another agent")
    if person and c.get("sub") != person: raise Refused("another person")


class Page(html.parser.HTMLParser):
    def __init__(self, text):
        super().__init__(); self.forms = []; self.text = []; self.skip = False; self.feed(text)
        self.text = re.sub(r"\s+", " ", " ".join(self.text)).strip()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.skip = tag in ("script", "style")
        if tag == "form": self.forms.append((a.get("action", ""), {}))
        elif tag in ("input", "button") and a.get("name") and self.forms: self.forms[-1][1][a["name"]] = a.get("value") or ""

    def handle_endtag(self, tag): self.skip = False

    def handle_data(self, d):
        if not self.skip: self.text.append(d)


def login(a):
    """A browser: follow redirects, fill in the password form, answer the consent page."""
    op = opener(urllib.request.HTTPCookieProcessor(cookiejar.CookieJar()))
    state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = {"client_id": a.client, "redirect_uri": REDIRECT, "response_type": "code", "scope": a.scope, "state": state,
         "code_challenge": challenge, "code_challenge_method": "S256"}
    if a.idp: q["kc_idp_hint"] = a.idp
    url, data, tried = endpoint(a.realm, "auth") + "?" + urllib.parse.urlencode(q), None, False
    for _ in range(25):
        r, text = http(url, data, op=op)
        data = None
        if r.status in (301, 302, 303, 307):
            url = urllib.parse.urljoin(url, r.headers["Location"])
            if url.startswith(REDIRECT): break
            continue
        page = Page(text)
        form = next((f for f in page.forms if "password" in f[1] or "accept" in f[1]), None)
        if not form: raise Refused(f"sign-in stopped, {r.status}: {page.text[:400]}")
        action, fields = form
        if "accept" in fields:
            print("consent page:", page.text[:1000])
            fields.pop("accept" if a.decline else "cancel", None)
        elif tried: raise Refused("sign-in refused: " + page.text[:400])
        else:
            tried = True
            fields.update(username=a.user, password=read(a.password_file))
        url, data = urllib.parse.urljoin(url, action), fields
    else: raise RuntimeError("too many pages")
    back = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    if back.get("state") != state: raise RuntimeError("state does not match")
    if "code" not in back: raise Refused("sign-in returned " + json.dumps(back))
    write(a.out, answer(endpoint(a.realm, "token"), {"grant_type": "authorization_code", "client_id": a.client,
                        "code": back["code"], "redirect_uri": REDIRECT, "code_verifier": verifier}))
    c = claims(json.load(open(a.out))["access_token"])
    print("may_act:", json.dumps(c.get("may_act")), "aud:", c.get("aud"), "groups/scope:", c.get("scope"))
    if a.may_act == "yes" and not c.get("may_act"): sys.exit("no may_act in the token")
    if a.may_act == "no" and c.get("may_act"): sys.exit("may_act in the token")


def find(record, token):
    """The one session that got this token: our record is the only link, Keycloak never sees the session."""
    jti = claims(token).get("jti")
    hits = [e for e in map(json.loads, open(record)) if jti and e["jti"] == jti]
    if len(hits) != 1: raise Refused(f"token is in the record {len(hits)} times")
    return hits[0]


def note(a, token):
    """The proxy holds the agent's fixed identity and the session's.  It writes down which session got the
    token before anybody receives it, so a token that cannot be recorded is not handed out."""
    fixed, own = (claims(read(x))["sub"] for x in (a.svid, a.session_svid))
    m = re.fullmatch(re.escape(fixed) + r"/session/([a-z0-9-]{12,63})", own)
    if not m: sys.exit(f"{own} is not a session of {fixed}")
    c = claims(token)
    e = {"time": int(time.time()), "session": m.group(1), "agent": fixed, "person": c["sub"], "issuer": c["iss"],
         "jti": c["jti"], "exp": c["exp"]}
    with open(a.record, "a") as f:
        f.write(json.dumps(e) + "\n"); f.flush(); os.fsync(f.fileno())
    print("recorded:", json.dumps(e))


def svid(a): return {"client_assertion_type": SPIFFE_ASSERTION, "client_assertion": read(a.svid)}


def actor(a):
    write(a.out, answer(endpoint(a.realm, "token"), {"grant_type": "client_credentials", "client_id": a.client, **svid(a)}))


def exchange(a):
    if bool(a.record) != bool(a.session_svid): sys.exit("--record and --session-svid belong together")
    d = {"grant_type": EXCHANGE, "client_id": a.client, **svid(a), "audience": a.audience,
         "subject_token": json.load(open(a.subject))["access_token"], "subject_token_type": ACCESS}
    if a.actor: d.update(actor_token=json.load(open(a.actor))["access_token"], actor_token_type=ACCESS)
    t = answer(endpoint(a.realm, "token"), d)
    if a.record: note(a, t["access_token"])
    write(a.out, t)
    c, s = claims(t["access_token"]), claims(d["subject_token"])
    print(json.dumps({k: c.get(k) for k in ("iss", "sub", "azp", "act", "aud", "iat", "exp", "jti", "sid")}))
    if c["exp"] > s["exp"]: sys.exit("the delegated token outlives the person's token")
    if "refresh_token" in t: sys.exit("the agent got a refresh token")


def refresh(a):
    t = answer(endpoint(a.realm, "token"), {"grant_type": "refresh_token", "client_id": a.client,
                                            "refresh_token": json.load(open(a.tokens))["refresh_token"]})
    write(a.tokens, t)
    c = claims(t["access_token"])
    print("may_act:", json.dumps(c.get("may_act")))
    if a.may_act == "yes" and not c.get("may_act"): sys.exit("no may_act in the token")
    if a.may_act == "no" and c.get("may_act"): sys.exit("may_act in the token")


def introspect(a):
    r = answer(endpoint(a.realm, "token/introspect"), {"client_id": a.client, **svid(a),
                                                       "token": json.load(open(a.tokens))["access_token"]})
    print(json.dumps({k: r.get(k) for k in ("active", "sub", "act", "exp")}))
    if not r["active"]: raise Refused("not active")


def check(a):
    token = json.load(open(a.tokens))["access_token"]
    if a.tamper:
        h, p, s = token.split("."); c = claims(token); c["sub"] = "someone-else"
        token = ".".join((h, base64.urlsafe_b64encode(json.dumps(c).encode()).rstrip(b"=").decode(), s))
    c = verify(token, answer(endpoint(a.realm, "certs")), realm(a.realm), a.audience)
    gateway(c, a.agent, a.person)
    if a.record:
        e = find(a.record, token)
        if a.session and e["session"] != a.session: raise Refused("another session")
        if e["person"] != c["sub"] or e["issuer"] != c["iss"]: raise Refused("the record does not match the token")
        if a.ended and e["session"] in read(a.ended).split(): raise Refused("the session has ended")
        print("session:", e["session"])
    print("allowed:", c["act"]["client_id"], "for", c["sub"], "seconds left:", int(c["exp"] - time.time()))


def compare(a):
    """Two sessions of one agent for one person: Keycloak's tokens differ only in their own identifiers."""
    x, y = (claims(json.load(open(p))["access_token"]) for p in (a.first, a.second))
    for k in ("iss", "sub", "azp", "act", "aud"):
        if x.get(k) != y.get(k): sys.exit(f"{k} differs: {x.get(k)} {y.get(k)}")
    print("jti:", x.get("jti"), y.get("jti"))
    if not x.get("jti") or not y.get("jti") or x["jti"] == y["jti"]: sys.exit("the tokens cannot be told apart")


def jti(a): print(claims(json.load(open(a.tokens))["access_token"])["jti"])


def wait_expiry(a):
    s = read(a.file)
    token = json.loads(s)["access_token"] if s.startswith("{") else s
    left = claims(token)["exp"] - time.time()
    print("seconds until it expires:", int(left))
    time.sleep(max(0, left) + 2)


def scim(a):
    """What Okta's or Entra's provisioning does when somebody leaves."""
    t = answer(endpoint(a.realm, "token"), {"grant_type": "client_credentials", "client_id": "scim-provisioner",
                                            "client_secret": json.load(open(a.passwords))["scim"]})["access_token"]
    h = {"Authorization": "Bearer " + t, "Content-Type": "application/scim+json"}
    u = f"{realm(a.realm)}/scim/v2/Users"
    found = answer(u + "?" + urllib.parse.urlencode({"filter": f'userName eq "{a.user}"'}), headers=h)["Resources"]
    if len(found) != 1: sys.exit(f"{len(found)} users found")
    body = {"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
            "Operations": [{"op": "replace", "path": "active", "value": a.active == "true"}]}
    answer(f"{u}/{found[0]['id']}", json.dumps(body).encode(), h, "PATCH")


def get(a):
    r, text = http(a.url)
    print(r.status, text[:300])
    if r.status != 200: raise Refused(str(r.status))


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--refused")
    sub = p.add_subparsers(required=True)

    def step(f, *pos, **opt):
        s = sub.add_parser(f.__name__)
        s.set_defaults(run=f)
        for x in pos: s.add_argument(x)
        for k, v in opt.items(): s.add_argument("--" + k.replace("_", "-"), **v)

    must, may, flag, act = {"required": True}, {}, {"action": "store_true"}, {"choices": ["yes", "no"]}
    step(login, "realm", "client", "user", "out", password_file=must, scope={"default": "openid"}, idp=may, decline=flag, may_act=act)
    step(actor, "realm", "client", "out", svid=must)
    step(exchange, "realm", "client", "out", svid=must, subject=must, actor=may, audience={"default": "demo-api"},
         record=may, session_svid=may)
    step(refresh, "realm", "client", "tokens", may_act=act)
    step(introspect, "realm", "client", "tokens", svid=must)
    step(check, "realm", "tokens", audience={"default": "demo-api"}, agent=may, person=may, tamper=flag,
         record=may, session=may, ended=may)
    step(compare, "first", "second")
    step(jti, "tokens")
    step(wait_expiry, "file")
    step(scim, "realm", "user", "active", passwords=must)
    step(get, "url")
    return p


def main():
    a = parser().parse_args()
    try: a.run(a)
    except Refused as e:
        print("refused:", e)
        sys.exit(0 if a.refused and re.search(a.refused, str(e)) else 1)
    if a.refused: sys.exit("it was not refused")


if __name__ == "__main__": main()
