--- /dev/null
+++ server/resource_create_freebsd.go
@@ -0,0 +1,45 @@
+package server
+
+import (
+	"fmt"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// validatePlatformResourceCreate rejects standard CRI limits before image or
+// runtime setup when this runtime cannot preserve their requested semantics.
+func validatePlatformResourceCreate(r *types.LinuxContainerResources) error {
+	if r == nil {
+		return nil
+	}
+	if r.MemoryLimitInBytes < 0 {
+		return fmt.Errorf("negative FreeBSD memory limit: %d", r.MemoryLimitInBytes)
+	}
+	if r.MemoryLimitInBytes > 0 {
+		return fmt.Errorf("FreeBSD hard memory limits are unsupported")
+	}
+	if r.GetMemorySwapLimitInBytes() != 0 {
+		return fmt.Errorf("FreeBSD memory-swap limits are unsupported")
+	}
+	if r.GetOomScoreAdj() != 0 {
+		return fmt.Errorf("FreeBSD OOM-score adjustment is unsupported")
+	}
+	if r.GetCpusetMems() != "" {
+		return fmt.Errorf("FreeBSD NUMA memory-node affinity is unsupported")
+	}
+	if r.CpuShares < 0 || r.CpuShares == 1 || r.CpuShares > 262144 {
+		return fmt.Errorf("invalid FreeBSD CPU shares: %d", r.CpuShares)
+	}
+	if r.CpuShares > 2 {
+		return fmt.Errorf("FreeBSD CPU weight enforcement is unsupported")
+	}
+	if r.CpuQuota < -1 {
+		return fmt.Errorf("invalid FreeBSD CPU quota: %d", r.CpuQuota)
+	}
+	if r.CpuQuota > 0 {
+		return fmt.Errorf("FreeBSD CPU quota enforcement is unsupported")
+	}
+	if r.CpuPeriod != 0 && r.CpuPeriod != 100000 {
+		return fmt.Errorf("FreeBSD CPU period enforcement is unsupported")
+	}
+	return nil
+}
