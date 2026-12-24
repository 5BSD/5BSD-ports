--- /dev/null
+++ internal/oci/resource_status_other.go
@@ -0,0 +1,10 @@
+//go:build !freebsd
+
+package oci
+
+import types "k8s.io/cri-api/pkg/apis/runtime/v1"
+
+// ContainerResourceStatus is the container's acknowledged resources.
+func (r *Runtime) ContainerResourceStatus(c *Container) (*types.ContainerResources, error) {
+	return c.GetResources(), nil
+}
