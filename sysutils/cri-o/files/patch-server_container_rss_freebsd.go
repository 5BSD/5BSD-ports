--- /dev/null
+++ server/container_rss_freebsd.go
@@ -0,0 +1,22 @@
+package server
+
+import (
+	"fmt"
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// Reject normal CRI memory limits until the kernel/runtime provides hard
+// jail-wide enforcement. Do not silently weaken them to periodic RSS signals.
+func applyPlatformResourceLimits(g *generate.Generator, config *types.ContainerConfig) error {
+	const key = "io.5bsd.resources.rss.max"
+	delete(g.Config.Annotations, key)
+	limit := config.GetLinux().GetResources().GetMemoryLimitInBytes()
+	if limit < 0 {
+		return fmt.Errorf("negative FreeBSD memory limit: %d", limit)
+	}
+	if limit > 0 {
+		return fmt.Errorf("FreeBSD hard memory limits are unsupported (requested %d bytes)", limit)
+	}
+	return nil
+}
