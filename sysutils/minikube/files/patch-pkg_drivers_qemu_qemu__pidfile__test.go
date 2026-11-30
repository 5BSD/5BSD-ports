--- /dev/null
+++ pkg/drivers/qemu/qemu_pidfile_test.go
@@ -0,0 +1,67 @@
+package qemu
+
+import (
+	"errors"
+	"fmt"
+	"os"
+	"strings"
+	"syscall"
+	"testing"
+)
+
+func TestPIDFileRunning(t *testing.T) {
+	cases := []struct {
+		name, content     string
+		readErr, probeErr error
+		wantRunning       bool
+		wantErr           error
+		wantProbe         bool
+	}{
+		{name: "missing", readErr: os.ErrNotExist},
+		{name: "read permission", readErr: os.ErrPermission, wantErr: os.ErrPermission},
+		{name: "read failure", readErr: syscall.EIO, wantErr: syscall.EIO},
+		{name: "invalid", content: "123x", wantErr: syscall.EINVAL},
+		{name: "empty", content: "", wantErr: syscall.EINVAL},
+		{name: "zero", content: "0", wantErr: syscall.EINVAL},
+		{name: "negative", content: "-1", wantErr: syscall.EINVAL},
+		{name: "live", content: "  42\n", wantRunning: true, wantProbe: true},
+		{name: "absent", content: "42", probeErr: syscall.ESRCH, wantProbe: true},
+		{name: "wrapped absent", content: "42", probeErr: fmt.Errorf("probe: %w", syscall.ESRCH), wantProbe: true},
+		{name: "permission", content: "42", probeErr: syscall.EPERM, wantErr: syscall.EPERM, wantProbe: true},
+		{name: "probe I/O failure", content: "42", probeErr: syscall.EIO, wantErr: syscall.EIO, wantProbe: true},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			probed := false
+			read := func(path string) ([]byte, error) {
+				if path != "pidfile" {
+					t.Fatalf("path=%q", path)
+				}
+				return []byte(tc.content), tc.readErr
+			}
+			probe := func(pid int) error {
+				probed = true
+				if pid != 42 {
+					t.Fatalf("pid=%d", pid)
+				}
+				return tc.probeErr
+			}
+			got, err := pidFileRunning("pidfile", read, probe)
+			if got != tc.wantRunning || probed != tc.wantProbe {
+				t.Fatalf("running=%t probe=%t err=%v", got, probed, err)
+			}
+			if tc.wantErr == nil && err != nil {
+				t.Fatalf("unexpected error %v", err)
+			}
+			if tc.wantErr != nil && err == nil {
+				t.Fatal("expected error")
+			}
+			if tc.wantErr != nil && tc.wantErr != syscall.EINVAL && !errors.Is(err, tc.wantErr) {
+				t.Fatalf("error loses cause: %v", err)
+			}
+			if tc.wantErr == syscall.EINVAL && !strings.Contains(err.Error(), "invalid QEMU pid") {
+				t.Fatalf("wrong error %v", err)
+			}
+		})
+	}
+}
