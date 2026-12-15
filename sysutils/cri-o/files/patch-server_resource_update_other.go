--- /dev/null
+++ server/resource_update_other.go
@@ -0,0 +1,17 @@
+//go:build !freebsd
+
+package server
+
+import (
+	"github.com/cri-o/cri-o/internal/oci"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// Preserve upstream behavior on platforms outside this port.
+func validatePlatformResourceUpdate(_ *types.LinuxContainerResources, _ *types.WindowsContainerResources) error {
+	return nil
+}
+
+func validatePlatformResourceUpdateWith(_ *types.LinuxContainerResources, _ *types.WindowsContainerResources, _ oci.RDOMCaps) error {
+	return nil
+}
