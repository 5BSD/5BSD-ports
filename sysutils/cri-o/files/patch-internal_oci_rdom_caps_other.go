--- /dev/null
+++ internal/oci/rdom_caps_other.go
@@ -0,0 +1,12 @@
+//go:build !freebsd
+
+package oci
+
+import "context"
+
+// RDOMCaps: resource domains are a FreeBSD feature; no other platform
+// enforces anything through them.
+func (r *Runtime) RDOMCaps(_ context.Context, _ string) RDOMCaps { return RDOMCaps{} }
+
+// SweepRDOM: no other platform makes resource domains.
+func (r *Runtime) SweepRDOM(_ context.Context, _ string, _ []string) error { return nil }
