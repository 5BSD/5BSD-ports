--- /dev/null
+++ internal/config/seccomp/profile_freebsd_test.go
@@ -0,0 +1,26 @@
+package seccomp
+
+import (
+	"errors"
+	"testing"
+)
+
+func TestFreeBSDConfiguredSeccompProfile(t *testing.T) {
+	c := New()
+	if !c.IsDisabled() {
+		t.Fatal("seccomp unexpectedly enabled")
+	}
+	for _, path := range []string{"/etc/crio/seccomp.json", "/does-not-exist", "relative.json", "unconfined", " "} {
+		t.Run(path, func(t *testing.T) {
+			if err := c.LoadProfile(path); !errors.Is(err, errors.ErrUnsupported) {
+				t.Fatalf("explicit profile %q must fail as unsupported, got %v", path, err)
+			}
+		})
+	}
+	if err := c.LoadProfile(""); err != nil {
+		t.Fatalf("omitted profile: %v", err)
+	}
+	if err := c.LoadDefaultProfile(); err != nil {
+		t.Fatalf("disabled platform default: %v", err)
+	}
+}
