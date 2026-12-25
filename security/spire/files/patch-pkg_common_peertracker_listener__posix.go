--- pkg/common/peertracker/listener_posix.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/common/peertracker/listener_posix.go
@@ -10,7 +10,7 @@ type ListenerFactoryOS struct {
 
 func (lf *ListenerFactory) ListenUnix(network string, laddr *net.UnixAddr) (*Listener, error) {
 	if lf.NewUnixListener == nil {
-		lf.NewUnixListener = net.ListenUnix
+		lf.NewUnixListener = listenUnix
 	}
 	if lf.NewTracker == nil {
 		lf.NewTracker = NewTracker
