--- internal/globalratelimit/runner/runner_test.go.orig
+++ internal/globalratelimit/runner/runner_test.go
@@ -12,7 +12,6 @@
 	"net"
 	"os"
 	"path/filepath"
-	"strconv"
 	"testing"
 	"time"
 
@@ -369,7 +368,7 @@
 
 	// If Close returned before serveXdsConfigServer's grpc.Server had
 	// actually stopped and released the listener, this bind would fail.
-	addr := net.JoinHostPort(XdsGrpcSotwConfigServerAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort))
+	addr := r.listenAddress()
 	l, err := net.Listen("tcp", addr)
 	require.NoError(t, err, "xDS config server port should be free immediately after Close returns")
 	require.NoError(t, l.Close())
@@ -379,7 +378,7 @@
 	r := newHostModeRunner(t)
 
 	// Occupy the config server port so Start can't bind it.
-	addr := net.JoinHostPort(XdsGrpcSotwConfigServerAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort))
+	addr := r.listenAddress()
 	l, err := net.Listen("tcp", addr)
 	require.NoError(t, err)
 	defer l.Close()
