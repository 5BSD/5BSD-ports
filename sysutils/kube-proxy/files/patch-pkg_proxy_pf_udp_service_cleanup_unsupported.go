--- pkg/proxy/pf/udp_service_cleanup_unsupported.go.orig
+++ pkg/proxy/pf/udp_service_cleanup_unsupported.go
@@ -0,0 +1,12 @@
+//go:build !freebsd || !cgo
+
+package pf
+
+import (
+	"context"
+	"fmt"
+)
+
+func removeUDPExistingStates(context.Context, []udpExistingStateID) (int, error) {
+	return 0, fmt.Errorf("PF state deletion disabled: DIOCUDPSTATECOND bridge is not integrated")
+}
