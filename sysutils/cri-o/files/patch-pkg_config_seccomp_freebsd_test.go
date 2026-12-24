--- /dev/null
+++ pkg/config/seccomp_freebsd_test.go
@@ -0,0 +1,41 @@
+package config_test
+
+import (
+	"errors"
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/cri-o/cri-o/pkg/config"
+)
+
+func TestFreeBSDRuntimeHandlerSeccompProfile(t *testing.T) {
+	executable, err := os.Executable()
+	if err != nil {
+		t.Fatal(err)
+	}
+	existing := filepath.Join(t.TempDir(), "seccomp.json")
+	if err := os.WriteFile(existing, []byte(`{"defaultAction":"SCMP_ACT_ERRNO"}`), 0600); err != nil {
+		t.Fatal(err)
+	}
+	for _, tc := range []struct {
+		name, profile string
+		rejected      bool
+	}{
+		{"omitted", "", false},
+		{"existing", existing, true},
+		{"missing", filepath.Join(t.TempDir(), "missing.json"), true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			handler := &config.RuntimeHandler{RuntimePath: executable, RuntimeType: config.DefaultRuntimeType, SeccompProfile: tc.profile}
+			err := handler.Validate("test-runtime")
+			if tc.rejected {
+				if !errors.Is(err, errors.ErrUnsupported) {
+					t.Fatalf("expected unsupported profile, got %v", err)
+				}
+			} else if err != nil {
+				t.Fatalf("omitted profile: %v", err)
+			}
+		})
+	}
+}
