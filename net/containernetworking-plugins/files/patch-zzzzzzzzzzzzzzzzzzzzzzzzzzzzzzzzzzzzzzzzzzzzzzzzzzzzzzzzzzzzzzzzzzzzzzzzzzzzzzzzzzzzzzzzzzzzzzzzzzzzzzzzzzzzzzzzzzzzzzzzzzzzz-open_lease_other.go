--- /dev/null
+++ plugins/ipam/host-local/backend/disk/open_lease_other.go
@@ -0,0 +1,19 @@
+//go:build !freebsd
+
+package disk
+
+import (
+	"fmt"
+	"os"
+)
+
+func openLeaseFile(path string) (*os.File, error) {
+	st, e := os.Lstat(path)
+	if e != nil {
+		return nil, e
+	}
+	if !st.Mode().IsRegular() {
+		return nil, fmt.Errorf("not a regular lease file")
+	}
+	return os.Open(path)
+}
