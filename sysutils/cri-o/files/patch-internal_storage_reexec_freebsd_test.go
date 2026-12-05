--- /dev/null
+++ internal/storage/reexec_freebsd_test.go
@@ -0,0 +1,16 @@
+//go:build freebsd
+
+package storage_test
+
+import (
+	"go.podman.io/storage/pkg/reexec"
+	"os"
+	"testing"
+)
+
+func TestMain(m *testing.M) {
+	if reexec.Init() {
+		return
+	}
+	os.Exit(m.Run())
+}
