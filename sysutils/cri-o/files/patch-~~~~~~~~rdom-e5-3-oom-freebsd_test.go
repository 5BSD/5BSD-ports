--- /dev/null
+++ internal/oci/oom_platform_freebsd_test.go
@@ -0,0 +1,89 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"context"
+	"os"
+	"path/filepath"
+	"testing"
+)
+
+func TestPlatformOOMRequiresMemoryEvidenceAndNoStop(t *testing.T) {
+	for _, tc := range []struct {
+		name     string
+		exit     int32
+		stopping bool
+		final    string // "" = no rdom-final.json
+		want     bool
+	}{
+		{"eligible fault", 138, false, `{"memory_evidence":true,"stop_requested":null}`, true},
+		{"zero exit", 0, false, `{"memory_evidence":true,"stop_requested":null}`, false},
+		{"CRI stop in progress", 143, true, `{"memory_evidence":true,"stop_requested":null}`, false},
+		{"persisted stop request", 143, false, `{"memory_evidence":true,"stop_requested":{"signal":15}}`, false},
+		{"no memory evidence", 1, false, `{"memory_evidence":false,"stop_requested":null}`, false},
+		{"missing stop evidence", 1, false, `{"memory_evidence":true}`, false},
+		{"malformed final readback", 1, false, `{`, false},
+		{"no final readback", 138, false, ``, false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			bundle := t.TempDir()
+			if tc.final != "" {
+				if err := os.WriteFile(filepath.Join(bundle, "rdom-final.json"), []byte(tc.final), 0o600); err != nil {
+					t.Fatal(err)
+				}
+			}
+			c := &Container{bundlePath: bundle, state: &ContainerState{ExitCode: &tc.exit}, stopping: tc.stopping}
+			if got := platformOOMQualifies(c); got != tc.want {
+				t.Fatalf("got %v, want %v", got, tc.want)
+			}
+		})
+	}
+}
+
+// E5-3 review 1 L4/L5: the decision UpdateContainerStatus applies (the block
+// calls platformOOMKilled and nothing else).  Red before the fix: an ignored
+// marker stayed, and the early-return path (first `state` failed) never read
+// the final readback.
+func TestPlatformOOMKilledMarkerAndEarlyReturn(t *testing.T) {
+	const eligible = `{"memory_evidence":true,"stop_requested":null}`
+	for _, tc := range []struct {
+		name        string
+		exit        int32
+		marker      bool
+		final       string
+		stateFailed bool
+		want        bool
+		markerAfter bool
+	}{
+		{"marker and rule", 138, true, eligible, false, true, true},
+		{"marker, zero exit: ignored and removed", 0, true, eligible, false, false, false},
+		{"marker, persisted stop: ignored and removed", 143, true, `{"memory_evidence":true,"stop_requested":{"signal":15}}`, false, false, false},
+		{"rule without marker", 138, false, eligible, false, false, false},
+		{"early return reads the final readback", 138, false, eligible, true, true, false},
+		{"early return, zero exit", 0, false, eligible, true, false, false},
+		{"early return, no final readback", 138, true, ``, true, false, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			bundle := t.TempDir()
+			if tc.final != "" {
+				if err := os.WriteFile(filepath.Join(bundle, "rdom-final.json"), []byte(tc.final), 0o600); err != nil {
+					t.Fatal(err)
+				}
+			}
+			if tc.marker {
+				if err := os.WriteFile(filepath.Join(bundle, "oom"), nil, 0o600); err != nil {
+					t.Fatal(err)
+				}
+			}
+			c := &Container{bundlePath: bundle, state: &ContainerState{ExitCode: &tc.exit}}
+			if got := platformOOMKilled(context.Background(), c, tc.stateFailed); got != tc.want {
+				t.Fatalf("got %v, want %v", got, tc.want)
+			}
+			_, err := os.Stat(filepath.Join(bundle, "oom"))
+			if (err == nil) != tc.markerAfter {
+				t.Fatalf("marker present=%v, want %v", err == nil, tc.markerAfter)
+			}
+		})
+	}
+}
