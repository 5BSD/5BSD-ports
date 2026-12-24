--- /dev/null
+++ internal/oci/runtime_rss_freebsd.go
@@ -0,0 +1,12 @@
+package oci
+
+import "context"
+
+func (r *runtimeOCI) validatePlatformResourceLimits(ctx context.Context, c *Container) error {
+	if _, limited := c.Spec().Annotations["io.5bsd.resources.rss.max"]; !limited {
+		return nil
+	}
+	// Inspect the selected executable, including platform overrides. Old runtimes
+	// ignore unknown annotations; require explicit support before creating a jail.
+	return requireRSSRuntime(ctx, c.RuntimePathForPlatform(r))
+}
