--- /dev/null
+++ server/container_rss_freebsd.go
@@ -0,0 +1,21 @@
+package server
+
+import (
+	"fmt"
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// Remove the obsolete RSS-limit annotation. Standard OCI memory resources are
+// preserved for ocijail's resource-domain create path after CRI preflight.
+func applyPlatformResourceLimits(g *generate.Generator, config *types.ContainerConfig) error {
+	const key = "io.5bsd.resources.rss.max"
+	delete(g.Config.Annotations, key)
+	limit := config.GetLinux().GetResources().GetMemoryLimitInBytes()
+	if limit < 0 {
+		return fmt.Errorf("negative FreeBSD memory limit: %d", limit)
+	}
+	// A positive standard OCI memory limit is applied by ocijail's rdom
+	// create path. CRI preflight checked the runtime and kernel capabilities.
+	return nil
+}
