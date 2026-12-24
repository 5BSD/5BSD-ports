--- /dev/null
+++ internal/oci/rdom_sweep_freebsd.go
@@ -0,0 +1,53 @@
+package oci
+
+import (
+	"context"
+	"fmt"
+	"os/exec"
+	"strings"
+	"time"
+
+	"github.com/cri-o/cri-o/internal/log"
+	"github.com/cri-o/cri-o/pkg/config"
+)
+
+// rdomSweepTimeout bounds one sweep: it never waits for a container lock, so it
+// is a short operation; the bound is for a runtime that hangs.
+const rdomSweepTimeout = 60 * time.Second
+
+// rdomSweepArgs is the command line of `ocijail rdom sweep`: the runtime root
+// of the handler and every sandbox id this CRI-O knows.
+func rdomSweepArgs(root string, keep []string) []string {
+	args := []string{rootFlag, root, "rdom", "sweep"}
+	for _, id := range keep {
+		args = append(args, "--keep", id)
+	}
+	return args
+}
+
+// SweepRDOM asks the runtime of the handler to retire the resource domains no
+// sandbox owns (design 3.4): the leftovers of a CRI-O or runtime crash during a
+// create.  keep is the set of sandbox ids CRI-O knows.  The runtime decides what
+// is an orphan by its own rule (state lock free, no jail, no members) and never
+// waits or kills; a runtime that enforces nothing through domains is not asked.
+func (r *Runtime) SweepRDOM(ctx context.Context, handler string, keep []string) error {
+	if !r.RDOMCaps(ctx, handler).CPUQuota {
+		return nil
+	}
+	rh, err := r.getRuntimeHandler(handler)
+	if err != nil {
+		return err
+	}
+	root := config.DefaultRuntimeRoot
+	if rh.RuntimeRoot != "" {
+		root = rh.RuntimeRoot
+	}
+	ctx, cancel := context.WithTimeout(ctx, rdomSweepTimeout)
+	defer cancel()
+	out, err := exec.CommandContext(ctx, rh.RuntimePath, rdomSweepArgs(root, keep)...).CombinedOutput()
+	if err != nil {
+		return fmt.Errorf("resource domain sweep by %s: %w: %s", rh.RuntimePath, err, strings.TrimSpace(string(out)))
+	}
+	log.Infof(ctx, "Resource domain sweep by %s: %s", rh.RuntimePath, strings.TrimSpace(string(out)))
+	return nil
+}
