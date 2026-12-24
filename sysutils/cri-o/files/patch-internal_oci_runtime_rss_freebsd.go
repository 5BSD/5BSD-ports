--- /dev/null
+++ internal/oci/runtime_rss_freebsd.go
@@ -0,0 +1,25 @@
+package oci
+
+import (
+	"context"
+	"fmt"
+)
+
+// removedRSSAnnotation was the sampled-RSS RCTL limit, removed in E5-3 (design
+// O4/C20): memory limits are linux.resources.memory.limit, enforced by the
+// container's resource domain.  CRI-O strips the annotation from what it
+// creates; a spec that still carries it is refused, so no container gets a
+// second, signal-based limit next to the domain's and no client's limit is
+// silently dropped.
+const removedRSSAnnotation = "io.5bsd.resources.rss.max"
+
+func (r *runtimeOCI) validatePlatformResourceLimits(_ context.Context, c *Container) error {
+	return refuseRemovedRSSAnnotation(c.Spec().Annotations)
+}
+
+func refuseRemovedRSSAnnotation(annotations map[string]string) error {
+	if _, limited := annotations[removedRSSAnnotation]; limited {
+		return fmt.Errorf("annotation %s is unsupported: the RCTL RSS limit was removed; use the CRI memory limit", removedRSSAnnotation)
+	}
+	return nil
+}
