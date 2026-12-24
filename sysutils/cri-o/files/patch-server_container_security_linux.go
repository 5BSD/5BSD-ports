--- /dev/null
+++ server/container_security_linux.go
@@ -0,0 +1,6 @@
+package server
+
+import types "k8s.io/cri-api/pkg/apis/runtime/v1"
+
+// Linux validates and applies profiles through its existing runtime backends.
+func validatePlatformSecurityContext(_ *types.ContainerConfig) error { return nil }
