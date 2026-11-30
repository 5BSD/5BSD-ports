--- /dev/null
+++ server/container_resource_create_linux.go
@@ -0,0 +1,5 @@
+package server
+
+import types "k8s.io/cri-api/pkg/apis/runtime/v1"
+
+func validatePlatformResourceCreate(_ *types.ContainerConfig) error { return nil }
