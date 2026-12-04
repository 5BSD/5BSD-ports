--- /dev/null
+++ server/container_rss_linux.go
@@ -0,0 +1,8 @@
+package server
+
+import (
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+func applyPlatformResourceLimits(_ *generate.Generator, _ *types.ContainerConfig) error { return nil }
