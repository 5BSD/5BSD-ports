--- /dev/null
+++ server/container_resource_create_freebsd.go
@@ -0,0 +1,24 @@
+package server
+
+import (
+	"fmt"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// Validate the original CRI request before conversion, storage or NRI callbacks.
+// A periodic RSS signal is not a hard memory limit; CPU placement is not bandwidth.
+func validatePlatformResourceCreate(config *types.ContainerConfig) error {
+	r := config.GetLinux().GetResources()
+	if r == nil {
+		return nil
+	}
+	switch {
+	case r.MemoryLimitInBytes != 0:
+		return fmt.Errorf("hard memory limits are unsupported on FreeBSD")
+	case r.CpuQuota != 0 || r.CpuPeriod != 0:
+		return fmt.Errorf("CPU quota/period are unsupported on FreeBSD")
+	case r.CpuShares != 0:
+		return fmt.Errorf("CPU shares are unsupported on FreeBSD")
+	}
+	return nil
+}
