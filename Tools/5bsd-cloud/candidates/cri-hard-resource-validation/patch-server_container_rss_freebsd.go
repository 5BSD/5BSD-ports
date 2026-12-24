--- /dev/null
+++ server/container_rss_freebsd.go
@@ -0,0 +1,34 @@
+package server
+
+import (
+	"fmt"
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// Revalidate both the CRI input and final OCI spec after NRI. Conversion may
+// discard fields and NRI may introduce limits absent from the original request.
+// Never synthesize experimental RSS annotations from standard CRI memory limits.
+func applyPlatformResourceLimits(g *generate.Generator, config *types.ContainerConfig) error {
+	if err := validatePlatformResourceCreate(config); err != nil {
+		return err
+	}
+	if g.Config.Linux != nil && g.Config.Linux.Resources != nil {
+		r := g.Config.Linux.Resources
+		if r.Memory != nil && r.Memory.Limit != nil && *r.Memory.Limit != 0 {
+			return fmt.Errorf("hard OCI memory limits are unsupported on FreeBSD")
+		}
+		if c := r.CPU; c != nil {
+			if (c.Quota != nil && *c.Quota != 0) || (c.Period != nil && *c.Period != 0) {
+				return fmt.Errorf("OCI CPU quota/period are unsupported on FreeBSD")
+			}
+			if c.Shares != nil && *c.Shares != 0 {
+				return fmt.Errorf("OCI CPU shares are unsupported on FreeBSD")
+			}
+		}
+	}
+	// Preserve the existing CRI boundary: caller/plugin annotations must not
+	// enable experimental RSS policy. Direct ocijail annotation use is unchanged.
+	delete(g.Config.Annotations, "io.5bsd.resources.rss.max")
+	return nil
+}
