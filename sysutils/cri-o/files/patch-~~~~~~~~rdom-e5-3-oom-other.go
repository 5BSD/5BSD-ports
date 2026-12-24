--- /dev/null
+++ internal/oci/oom_platform_other.go
@@ -0,0 +1,19 @@
+//go:build !freebsd
+
+package oci
+
+import (
+	"context"
+	"os"
+	"path/filepath"
+)
+
+// platformOOMKilled is upstream's rule: conmon's <bundle>/oom marker, read only
+// after a successful `state`.
+func platformOOMKilled(_ context.Context, c *Container, stateFailed bool) bool {
+	if stateFailed {
+		return false
+	}
+	_, err := os.Stat(filepath.Join(c.bundlePath, "oom"))
+	return err == nil
+}
