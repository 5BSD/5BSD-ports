--- pkg/proxy/pf/udp_inventory_unsupported.go.orig
+++ pkg/proxy/pf/udp_inventory_unsupported.go
@@ -0,0 +1,14 @@
+//go:build !freebsd || !cgo
+
+package pf
+
+import "context"
+
+func nativeUDPInventory(ctx context.Context) (udpPlanInventory, error) {
+	if ctx != nil {
+		if err := ctx.Err(); err != nil {
+			return udpPlanInventory{}, err
+		}
+	}
+	return udpPlanInventory{}, errUDPInventoryUnsupported
+}
