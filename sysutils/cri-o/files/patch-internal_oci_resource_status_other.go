--- /dev/null
+++ internal/oci/resource_status_other.go
@@ -0,0 +1,9 @@
+//go:build !freebsd
+
+package oci
+
+import types "k8s.io/cri-api/pkg/apis/runtime/v1"
+
+func (c *Container) ResourceStatus() (*types.ContainerResources, error) {
+	return c.GetResources(), nil
+}
