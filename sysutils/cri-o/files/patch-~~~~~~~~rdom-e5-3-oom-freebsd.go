--- /dev/null
+++ internal/oci/oom_platform_freebsd.go
@@ -0,0 +1,31 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"encoding/json"
+	"os"
+	"path/filepath"
+)
+
+// platformOOMQualifies applies the E5-3 rule to ocijail’s final readback. The
+// runtime marker alone is insufficient: status must also show a nonzero exit,
+// no in-process stop request, no persisted stop_requested record, and positive
+// own-domain memory evidence.
+func platformOOMQualifies(c *Container) bool {
+	if c == nil || c.state == nil || c.state.ExitCode == nil || *c.state.ExitCode == 0 || c.Stopping() {
+		return false
+	}
+	data, err := os.ReadFile(filepath.Join(c.bundlePath, "rdom-final.json"))
+	if err != nil {
+		return false
+	}
+	var final struct {
+		MemoryEvidence bool `json:"memory_evidence"`
+		StopRequested json.RawMessage `json:"stop_requested"`
+	}
+	if err := json.Unmarshal(data, &final); err != nil || !final.MemoryEvidence {
+		return false
+	}
+	return len(final.StopRequested) != 0 && string(final.StopRequested) == "null"
+}
