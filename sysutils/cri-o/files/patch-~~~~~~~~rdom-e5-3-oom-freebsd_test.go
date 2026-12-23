--- /dev/null
+++ internal/oci/oom_platform_freebsd_test.go
@@ -0,0 +1,34 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"os"
+	"path/filepath"
+	"testing"
+)
+
+func TestPlatformOOMRequiresMemoryEvidenceAndNoStop(t *testing.T) {
+	for _, tc := range []struct {
+		name string
+		exit int32
+		stopping bool
+		final string
+		want bool
+	}{
+		{"eligible fault", 138, false, `{"memory_evidence":true,"stop_requested":null}`, true},
+		{"zero exit", 0, false, `{"memory_evidence":true,"stop_requested":null}`, false},
+		{"CRI stop in progress", 143, true, `{"memory_evidence":true,"stop_requested":null}`, false},
+		{"persisted stop request", 143, false, `{"memory_evidence":true,"stop_requested":{"signal":15}}`, false},
+		{"no memory evidence", 1, false, `{"memory_evidence":false,"stop_requested":null}`, false},
+		{"missing stop evidence", 1, false, `{"memory_evidence":true}`, false},
+		{"malformed final readback", 1, false, `{`, false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			bundle := t.TempDir()
+			if err := os.WriteFile(filepath.Join(bundle, "rdom-final.json"), []byte(tc.final), 0600); err != nil { t.Fatal(err) }
+			c := &Container{bundlePath: bundle, state: &ContainerState{ExitCode: &tc.exit}, stopping: tc.stopping}
+			if got := platformOOMQualifies(c); got != tc.want { t.Fatalf("got %v, want %v", got, tc.want) }
+		})
+	}
+}
