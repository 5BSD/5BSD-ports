# tls.py PORT CERT KEY: an HTTPS server that answers every GET with "tls backend".
import http.server, ssl, sys
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        b = b"tls backend"; self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(sys.argv[2], sys.argv[3])
class T(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # The handshake is made in the request's thread, so a client that ends it does not end the server.
    def finish_request(self, s, a):
        try: s = c.wrap_socket(s, server_side=True)
        except OSError: return
        super().finish_request(s, a)
T(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
