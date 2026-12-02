--- /dev/null
+++ pkg/config/default_capabilities_linux.go
@@ -0,0 +1,8 @@
+package config
+
+import "github.com/cri-o/cri-o/internal/config/capabilities"
+
+// defaultCapabilities preserves CRI-O's upstream Linux defaults.
+func defaultCapabilities() capabilities.Capabilities {
+	return capabilities.Default()
+}
