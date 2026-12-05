--- /dev/null
+++ internal/oci/resource_update_guard_other.go
@@ -0,0 +1,8 @@
+//go:build !freebsd
+
+package oci
+
+// Preserve the existing update synchronization on other platforms.
+type resourceUpdateGuard struct{}
+
+func (g *resourceUpdateGuard) lock() func() { return func() {} }
