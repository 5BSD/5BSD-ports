--- pkg/common/peertracker/listener.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/common/peertracker/listener.go
@@ -41,6 +41,9 @@ func (l *Listener) Accept() (net.Conn, error) {
 		switch conn.RemoteAddr().Network() {
 		case "unix":
 			caller, err = CallerFromUDSConn(conn)
+			if err == nil {
+				err = limitAcceptedConn(conn)
+			}
 		case "pipe":
 			caller, err = CallerFromNamedPipeConn(conn)
 		default:
