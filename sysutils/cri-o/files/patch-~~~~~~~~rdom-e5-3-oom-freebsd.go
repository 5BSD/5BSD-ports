--- /dev/null
+++ internal/oci/oom_platform_freebsd.go
@@ -0,0 +1,67 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"context"
+	"encoding/json"
+	"errors"
+	"io/fs"
+	"os"
+	"path/filepath"
+
+	"github.com/cri-o/cri-o/internal/log"
+)
+
+// platformOOMQualifies applies the E5-3 rule (design 3.5) to ocijail's final
+// readback: a nonzero exit, no in-process stop request, a final readback whose
+// stop_requested is literally null, and positive own-domain memory evidence.
+// A missing or malformed readback is no OOM.
+func platformOOMQualifies(c *Container) bool {
+	if c == nil || c.state == nil || c.state.ExitCode == nil || *c.state.ExitCode == 0 || c.Stopping() {
+		return false
+	}
+	data, err := os.ReadFile(filepath.Join(c.bundlePath, "rdom-final.json"))
+	if err != nil {
+		return false
+	}
+	var final struct {
+		MemoryEvidence bool            `json:"memory_evidence"`
+		StopRequested  json.RawMessage `json:"stop_requested"`
+	}
+	if err := json.Unmarshal(data, &final); err != nil || !final.MemoryEvidence {
+		return false
+	}
+	return len(final.StopRequested) != 0 && string(final.StopRequested) == "null"
+}
+
+// platformOOMKilled decides OOMKilled at the end of UpdateContainerStatus.
+//
+// After a successful `ocijail state` (stateFailed false) the runtime's marker
+// <bundle>/oom must exist AND the rule must hold; a marker the rule rejects is
+// removed, so a later status read cannot resurrect it (design 3.5, review 1 L5).
+//
+// When the first `state` failed (the jail or the state vanished, the exit-255
+// path; stateFailed true) the rule is applied to an rdom-final.json an earlier
+// successful `state` left, if any; without one the OOM status is unavailable
+// and a plain exit is reported, never a guessed OOM (review 1 L5).
+func platformOOMKilled(ctx context.Context, c *Container, stateFailed bool) bool {
+	if stateFailed {
+		if _, err := os.Stat(filepath.Join(c.bundlePath, "rdom-final.json")); err != nil {
+			log.Infof(ctx, "ocijail state failed for %s and there is no final readback; OOM status unavailable", c.ID())
+			return false
+		}
+		return platformOOMQualifies(c)
+	}
+	marker := filepath.Join(c.bundlePath, "oom")
+	if _, err := os.Stat(marker); err != nil {
+		return false
+	}
+	if platformOOMQualifies(c) {
+		return true
+	}
+	if err := os.Remove(marker); err != nil && !errors.Is(err, fs.ErrNotExist) {
+		log.Warnf(ctx, "Failed to remove the ignored oom marker of %s: %v", c.ID(), err)
+	}
+	return false
+}
