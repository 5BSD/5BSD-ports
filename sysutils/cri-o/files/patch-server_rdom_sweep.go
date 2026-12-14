--- /dev/null
+++ server/rdom_sweep.go
@@ -0,0 +1,25 @@
+package server
+
+import (
+	"context"
+
+	"github.com/cri-o/cri-o/internal/log"
+)
+
+// sweepRDOMDomains retires the resource domains of sandboxes this CRI-O does
+// not know (design 3.4): the leftovers of a crash during RunPodSandbox, for
+// which nobody will call delete.  It runs once at start, after the sandboxes
+// were restored, so the keep list is complete.  A failure is logged: a leaked
+// domain is reclaimed by the next sweep, and must not stop CRI-O from starting.
+func (s *Server) sweepRDOMDomains(ctx context.Context) {
+	keep := []string{}
+	for _, sb := range s.ContainerServer.ListSandboxes() {
+		keep = append(keep, sb.ID())
+	}
+	rt := s.ContainerServer.Runtime()
+	for name := range rt.Runtimes() {
+		if err := rt.SweepRDOM(ctx, name, keep); err != nil {
+			log.Warnf(ctx, "Resource domain sweep for runtime handler %q failed: %v", name, err)
+		}
+	}
+}
