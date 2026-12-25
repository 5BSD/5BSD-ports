# Test backend: plain HTTP on 3000 and 8080 and on a unix socket; an OpenAI-style chat endpoint
# that reports 10 tokens per answer.  Every request line and credential is logged to argv[1].
import http.server, json, os, socketserver, sys, threading
log = open(sys.argv[1], "a", buffering=1)
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def address_string(self): return "peer"
    def log_message(self, *a): pass
    def answer(self, body, ctype="application/json"):
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        log.write("GET %s\n" % self.path); self.answer(b"backend " + self.path.encode(), "text/plain")
    def do_POST(self):
        b = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if "Content-Length" in self.headers else self.chunks()
        log.write("POST %s\n" % self.path)
        if not self.path.endswith("/chat/completions"): return self.answer(b, "application/octet-stream")
        q = json.loads(b); use = {"prompt_tokens": 4, "completion_tokens": 6, "total_tokens": 10}
        base = {"id": "c1", "created": 1, "model": q["model"]}
        if q.get("stream"):
            ev = [dict(base, object="chat.completion.chunk", choices=[{"index": 0, "delta": {"content": w}, "finish_reason": None}]) for w in ("one", "two")]
            ev.append(dict(base, object="chat.completion.chunk", choices=[], usage=use))
            self.answer(b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in ev) + b"data: [DONE]\n\n", "text/event-stream")
        else:
            self.answer(json.dumps(dict(base, object="chat.completion", usage=use, choices=[{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "hello from the model"}}])).encode())
    def chunks(self):
        out = b""
        while (n := int(self.rfile.readline().split(b";")[0], 16)): out += self.rfile.read(n); self.rfile.readline()
        self.rfile.readline(); return out
class T(http.server.ThreadingHTTPServer): daemon_threads = True
class U(socketserver.ThreadingUnixStreamServer): daemon_threads = True
u = U(sys.argv[2], H); os.chmod(sys.argv[2], 0o666)
s = [u] + [T(("127.0.0.1", p), H) for p in (3000, 8080)]
for x in s[1:]: threading.Thread(target=x.serve_forever, daemon=True).start()
u.serve_forever()
