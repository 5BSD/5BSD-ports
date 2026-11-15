--- /dev/null
+++ internal/oci/resource_update_guard_freebsd.go
@@ -0,0 +1,17 @@
+//go:build freebsd
+
+package oci
+
+import "sync"
+
+// Serialize runtime application, persistence and publication of resource state.
+// This lock is outside opLock; callers must acquire it before opLock/metaLock.
+// Never hold it across NRI callbacks, which may request another resource update.
+type resourceUpdateGuard struct {
+	mu sync.Mutex
+}
+
+func (g *resourceUpdateGuard) lock() func() {
+	g.mu.Lock()
+	return g.mu.Unlock
+}
