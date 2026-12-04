--- /dev/null
+++ plugins/ipam/host-local/backend/disk/open_lease_freebsd.go
@@ -0,0 +1,27 @@
+//go:build freebsd
+
+package disk
+
+import (
+	"fmt"
+	"os"
+	"syscall"
+)
+
+func openLeaseFile(path string) (*os.File, error) {
+	fd, e := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK|syscall.O_CLOEXEC, 0)
+	if e != nil {
+		return nil, e
+	}
+	f := os.NewFile(uintptr(fd), path)
+	st, e := f.Stat()
+	if e != nil {
+		_ = f.Close()
+		return nil, e
+	}
+	if !st.Mode().IsRegular() {
+		_ = f.Close()
+		return nil, fmt.Errorf("not a regular lease file")
+	}
+	return f, nil
+}
