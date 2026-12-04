--- /dev/null
+++ server/container_cleanup_linux.go
@@ -0,0 +1,11 @@
+package server
+
+import (
+	"context"
+	"github.com/cri-o/cri-o/internal/lib/sandbox"
+	"github.com/cri-o/cri-o/internal/oci"
+)
+
+func (s *Server) cleanupStoppedPlatformTask(_ context.Context, _ *oci.Container, _ *sandbox.Sandbox) error {
+	return nil
+}
