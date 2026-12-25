# udp.py serve PORT: answer every datagram on 127.0.0.1:PORT with "backend " and its data.
# udp.py ask ADDRESS PORT [SIZE]: send three datagrams from one unconnected socket; exit 0 if each
# is answered by the backend and the answer comes from the address and port that were asked.
import socket, sys
if sys.argv[1] == "serve":
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", int(sys.argv[2])))
    while True:
        data, peer = s.recvfrom(65535); s.sendto(b"backend " + data, peer)
host, port, size = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 16
s = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(3)
for i in range(3):
    want = (b"%d " % i).ljust(size, b"x"); s.sendto(want, (host, port))
    try: data, peer = s.recvfrom(65535)
    except OSError as e: sys.exit("%s %d, datagram %d: %r" % (host, port, i, e))
    if peer[:2] != (host, port): sys.exit("asked %s %d, answered by %s %d" % (host, port, *peer[:2]))
    if data != b"backend " + want: sys.exit("wrong answer: %r" % data[:80])
print("3 answers from %s %d" % (host, port))
