--- /dev/null
+++ server/container_rss_freebsd.go
@@ -0,0 +1,23 @@
+package server
+
+import (
+	"fmt"
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"strconv"
+)
+
+// Set this after annotations/hooks so caller-supplied annotation values cannot
+// override CRI limits. This is experimental periodic RSS enforcement only.
+func applyPlatformResourceLimits(g *generate.Generator, config *types.ContainerConfig) error {
+	const key = "io.5bsd.resources.rss.max"
+	delete(g.Config.Annotations, key)
+	limit := config.GetLinux().GetResources().GetMemoryLimitInBytes()
+	if limit < 0 {
+		return fmt.Errorf("negative FreeBSD memory limit: %d", limit)
+	}
+	if limit > 0 {
+		g.AddAnnotation(key, strconv.FormatInt(limit, 10))
+	}
+	return nil
+}
