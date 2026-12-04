--- /dev/null
+++ internal/oci/portforward_namespace_freebsd.go
@@ -0,0 +1,18 @@
+package oci
+
+// freeBSDHostNetwork identifies an explicitly authorized host-network sandbox.
+// It cannot collide with a jail name, which cannot contain a slash.
+const freeBSDHostNetwork = "/"
+
+// PortForwardNamespace resolves the platform-specific forwarding target.
+// A missing namespace on an isolated sandbox must remain missing.
+func PortForwardNamespace(path string, hostNetwork bool) string {
+	if hostNetwork && path == "" {
+		return freeBSDHostNetwork
+	}
+	// Only the explicit host-network branch may mint the reserved target.
+	if path == freeBSDHostNetwork {
+		return ""
+	}
+	return path
+}
