--- /dev/null
+++ server/container_resource_transaction.go
@@ -0,0 +1,18 @@
+package server
+
+import (
+	"context"
+
+	"github.com/opencontainers/runtime-spec/specs-go"
+
+	"github.com/cri-o/cri-o/internal/oci"
+)
+
+// Both CRI and NRI use this path; plugin callbacks stay outside the guard.
+func (s *Server) updateContainerResourceState(ctx context.Context, c *oci.Container, resources *specs.LinuxResources) error {
+	return c.UpdateResourceState(func() error {
+		return s.ContainerServer.Runtime().UpdateContainer(ctx, c, resources)
+	}, func() {
+		s.UpdateContainerLinuxResources(c, resources)
+	})
+}
