--- /dev/null
+++ internal/oci/portforward_namespace_linux.go
@@ -0,0 +1,4 @@
+package oci
+
+// PortForwardNamespace preserves Linux namespace-path handling.
+func PortForwardNamespace(path string, hostNetwork bool) string { return path }
