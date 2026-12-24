--- /dev/null
+++ internal/oci/runtime_rss_linux.go
@@ -0,0 +1,7 @@
+package oci
+
+import "context"
+
+func (r *runtimeOCI) validatePlatformResourceLimits(_ context.Context, _ *Container) error {
+	return nil
+}
