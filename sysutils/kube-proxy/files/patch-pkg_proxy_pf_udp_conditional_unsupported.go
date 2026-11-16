--- pkg/proxy/pf/udp_conditional_unsupported.go.orig
+++ pkg/proxy/pf/udp_conditional_unsupported.go
@@ -0,0 +1,9 @@
+//go:build !freebsd || !cgo
+
+package pf
+
+import "context"
+
+func nativeUDPConditional(ctx context.Context, b udpConditionalBatch) ([]udpConditionalOutcome, error) {
+	return nil, errUDPConditionalUnsupported
+}
