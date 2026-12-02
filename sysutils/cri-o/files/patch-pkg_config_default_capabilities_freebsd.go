--- /dev/null
+++ pkg/config/default_capabilities_freebsd.go
@@ -0,0 +1,9 @@
+package config
+
+import "github.com/cri-o/cri-o/internal/config/capabilities"
+
+// Linuxulator does not implement Linux process capabilities. Do not advertise
+// CRI-O's Linux default set for containers on FreeBSD.
+func defaultCapabilities() capabilities.Capabilities {
+	return nil
+}
