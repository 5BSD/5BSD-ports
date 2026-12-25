# req.py WANT_STATUS URL [-H 'K: V']... [-d BODY | -f FILE] [-c CAFILE] [-o OUT]: exit 0 if the status is WANT_STATUS.
# -u SOCKET: connect to this unix socket instead of the URL's address.
import argparse, http.client, socket, ssl, sys, urllib.error, urllib.request
p = argparse.ArgumentParser(); p.add_argument("want"); p.add_argument("url")
p.add_argument("-H", action="append", default=[]); p.add_argument("-d"); p.add_argument("-f"); p.add_argument("-c"); p.add_argument("-o"); p.add_argument("-u")
a = p.parse_args(); body = open(a.f, "rb").read() if a.f else a.d.encode() if a.d else None
r = urllib.request.Request(a.url, body)
for h in a.H: k, v = h.split(":", 1); r.add_header(k, v.strip())
if body and not r.has_header("Content-type"): r.add_header("Content-Type", "application/json")
ctx = ssl.create_default_context(cafile=a.c) if a.c else None
class UnixConnection(http.client.HTTPConnection):
    def connect(self): self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(20); self.sock.connect(a.u)
class Unix(urllib.request.HTTPHandler):
    def http_open(self, r): return self.do_open(UnixConnection, r)
op = urllib.request.build_opener(urllib.request.ProxyHandler({}), *([urllib.request.HTTPSHandler(context=ctx)] if ctx else []), *([Unix()] if a.u else []))
try: x = op.open(r, timeout=20); st, out = x.status, x.read()
except urllib.error.HTTPError as e: st, out = e.code, e.read()
except Exception as e: st, out = 0, repr(e).encode()
if a.o: open(a.o, "wb").write(out)
print(st, "" if a.o else out[:600].decode("utf-8", "replace")); sys.exit(0 if str(st) == a.want else 1)
