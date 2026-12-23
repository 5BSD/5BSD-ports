--- pkg/common/peertracker/listener_posix.go.orig
+++ pkg/common/peertracker/listener_posix.go
@@ -2,7 +2,10 @@
 
 package peertracker
 
-import "net"
+import (
+	"errors"
+	"net"
+)
 
 type ListenerFactoryOS struct {
 	NewUnixListener func(network string, laddr *net.UnixAddr) (*net.UnixListener, error)
@@ -26,6 +29,12 @@
 	if err != nil {
 		return nil, err
 	}
+	if err := limitListener(l); errors.Is(err, errListenerNoDescriptor) {
+		lf.Log.Warn(err.Error())
+	} else if err != nil {
+		l.Close()
+		return nil, err
+	}
 
 	tracker, err := lf.NewTracker(lf.Log)
 	if err != nil {
