--- /dev/null
+++ server/rdom_caps.go
@@ -0,0 +1,19 @@
+package server
+
+import (
+	"context"
+
+	"github.com/cri-o/cri-o/internal/oci"
+)
+
+// rdomCaps reports what the runtime of the sandbox's handler enforces through
+// resource domains on this node.  An unknown sandbox falls back to the default
+// handler: the request then fails later for the missing sandbox, and a limit
+// is accepted only where a runtime really applies it.
+func (s *Server) rdomCaps(ctx context.Context, sandboxID string) oci.RDOMCaps {
+	handler := ""
+	if sb := s.getSandbox(ctx, sandboxID); sb != nil {
+		handler = sb.RuntimeHandler()
+	}
+	return s.ContainerServer.Runtime().RDOMCaps(ctx, handler)
+}
