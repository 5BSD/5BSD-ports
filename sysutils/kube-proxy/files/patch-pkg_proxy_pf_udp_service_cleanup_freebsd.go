--- pkg/proxy/pf/udp_service_cleanup_freebsd.go.orig
+++ pkg/proxy/pf/udp_service_cleanup_freebsd.go
@@ -0,0 +1,15 @@
+//go:build freebsd && cgo
+
+package pf
+
+import (
+	"context"
+	"fmt"
+)
+
+func removeUDPExistingStates(ctx context.Context, _ []udpExistingStateID) (int, error) {
+	if err := ctx.Err(); err != nil {
+		return 0, err
+	}
+	return 0, fmt.Errorf("PF state deletion disabled: DIOCUDPSTATECOND bridge is not integrated")
+}
