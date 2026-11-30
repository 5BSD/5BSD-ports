--- internal/oci/container.go.orig
+++ internal/oci/container.go
@@ -72,6 +72,7 @@
 	stopping           bool
 	stopDone           bool
 	stopLock           sync.Mutex
+	resourceUpdate     resourceUpdateGuard
 	// stopTimeoutChan is used to update the stop timeout.
 	// After the container goes into the kill loop, the channel must not be used
 	// because it is not controlled by the timeout anymore.
