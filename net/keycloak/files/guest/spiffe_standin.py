"""STAND-IN for a SPIRE server and its OIDC discovery provider.  FOR TESTS ONLY.

It signs JWT-SVIDs for whoever can read its key file and attests nobody: a
real SPIRE looks at the calling process.  What it speaks is the real thing: a
JWKS document over HTTPS and JWT-SVIDs, so Keycloak's configuration for it and
for SPIRE differs only in the address of the keys.

  spiffe_standin.py keygen KEYFILE
  spiffe_standin.py serve KEYFILE PORT CERT KEY
  spiffe_standin.py mint KEYFILE SPIFFE_ID AUDIENCE TTL [KID]
"""
import base64, hashlib, json, os, re, subprocess, sys, time


def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def openssl(*args, data=None):
    return subprocess.run(["openssl", *args], input=data, check=True, capture_output=True).stdout


def jwk(keyfile):
    m = re.search(rb"Modulus=([0-9A-F]+)", openssl("rsa", "-in", keyfile, "-noout", "-modulus"))
    n = b64(bytes.fromhex(m.group(1).decode()))
    kid = b64(hashlib.sha256(json.dumps({"e": "AQAB", "kty": "RSA", "n": n}, separators=(",", ":")).encode()).digest())
    return {"kty": "RSA", "alg": "RS256", "use": "sig", "kid": kid, "n": n, "e": "AQAB"}


def mint(keyfile, sub, aud, ttl, kid=None):
    now = int(time.time())
    head = {"alg": "RS256", "typ": "JWT", "kid": kid or jwk(keyfile)["kid"]}
    body = {"sub": sub, "aud": [aud], "iat": now, "exp": now + int(ttl)}
    signed = ".".join(b64(json.dumps(x, separators=(",", ":")).encode()) for x in (head, body))
    return signed + "." + b64(openssl("dgst", "-sha256", "-sign", keyfile, data=signed.encode()))


def serve(keyfile, port, cert, key):
    import http.server, ssl
    doc = json.dumps({"keys": [jwk(keyfile)]}).encode()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path == "/keys"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(doc) if ok else 0))
            self.end_headers()
            if ok: self.wfile.write(doc)

    s = http.server.ThreadingHTTPServer(("127.0.0.1", int(port)), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    s.socket = ctx.wrap_socket(s.socket, server_side=True)
    print("STAND-IN SPIFFE issuer on port", port, flush=True)
    s.serve_forever()


if __name__ == "__main__":
    cmd, a = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if cmd == "keygen" and len(a) == 1:
        os.umask(0o077)
        openssl("genrsa", "-out", a[0], "2048")
    elif cmd == "serve" and len(a) == 4: serve(*a)
    elif cmd == "mint" and len(a) in (4, 5): print(mint(*a))
    else: sys.exit(__doc__)
