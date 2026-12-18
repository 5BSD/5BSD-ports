diff --git a/pkg/common/peertracker/listener_posix.go b/pkg/common/peertracker/listener_posix.go
index 4fc0065..7257cd4 100644
--- a/pkg/common/peertracker/listener_posix.go
+++ b/pkg/common/peertracker/listener_posix.go
@@ -10,7 +10,7 @@ type ListenerFactoryOS struct {
 
 func (lf *ListenerFactory) ListenUnix(network string, laddr *net.UnixAddr) (*Listener, error) {
 	if lf.NewUnixListener == nil {
-		lf.NewUnixListener = net.ListenUnix
+		lf.NewUnixListener = defaultUnixListener
 	}
 	if lf.NewTracker == nil {
 		lf.NewTracker = NewTracker
