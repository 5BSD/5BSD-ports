--- pkg/common/peertracker/listener_posix.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/common/peertracker/listener_posix.go
@@ -26,6 +26,10 @@ func (lf *ListenerFactory) listenUnix(network string, 
 	if err != nil {
 		return nil, err
 	}
+	if err := limitListener(l); err != nil {
+		l.Close()
+		return nil, err
+	}
 
 	tracker, err := lf.NewTracker(lf.Log)
 	if err != nil {
