--- /dev/null
+++ server/resource_update_other.go
@@ -0,0 +1,10 @@
+//go:build !freebsd
+
+package server
+
+import types "k8s.io/cri-api/pkg/apis/runtime/v1"
+
+// Preserve upstream behavior on platforms outside this port.
+func validatePlatformResourceUpdate(_ *types.LinuxContainerResources, _ *types.WindowsContainerResources) error {
+	return nil
+}
