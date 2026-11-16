--- pkg/proxy/pf/udp_native_unsupported_test.go.orig
+++ pkg/proxy/pf/udp_native_unsupported_test.go
@@ -0,0 +1,20 @@
+//go:build !freebsd || !cgo
+
+package pf
+
+import (
+	"context"
+	"errors"
+	"testing"
+)
+
+func TestUDPUnsupportedNativePathsFailClosed(t *testing.T) {
+	inventory, err := nativeUDPInventory(context.Background())
+	if !errors.Is(err, errUDPInventoryUnsupported) || inventory.Complete || inventory.LocalCreator != 0 || len(inventory.States) != 0 {
+		t.Fatal("unsupported inventory invented evidence")
+	}
+	outcomes, err := nativeUDPConditional(context.Background(), udpConditionalBatch{Mode: udpConditionalDelete})
+	if !errors.Is(err, errUDPConditionalUnsupported) || len(outcomes) != 0 {
+		t.Fatal("unsupported native bridge invented outcome")
+	}
+}
