--- /dev/null
+++ internal/oci/resource_status_freebsd_nocgo.go
@@ -0,0 +1,12 @@
+//go:build freebsd && !cgo
+
+package oci
+
+import (
+	"fmt"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+func (r *Runtime) ContainerResourceStatus(_ *Container) (*types.ContainerResources, error) {
+	return nil, fmt.Errorf("FreeBSD resource status requires cgo")
+}
