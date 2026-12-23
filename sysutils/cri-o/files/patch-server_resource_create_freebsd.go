--- /dev/null
+++ server/resource_create_freebsd.go
@@ -0,0 +1,48 @@
+package server
+
+import (
+	"fmt"
+
+	"github.com/cri-o/cri-o/internal/oci"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// validatePlatformResourceCreate rejects standard CRI limits before image or
+// runtime setup when this runtime cannot preserve their requested semantics.
+// It is the strict form: no resource control is enforced, as on a kernel
+// without resource domains.
+func validatePlatformResourceCreate(r *types.LinuxContainerResources) error {
+	return validatePlatformResourceCreateWith(r, oci.RDOMCaps{})
+}
+
+// validatePlatformResourceCreateWith is the same check for a runtime that
+// enforces the controls in caps (E5-1: the CPU quota, when its kernel has
+// RDOM_CAP_CPU_BANDWIDTH).  Everything the runtime does not enforce stays
+// rejected here, before any image, storage or runtime side effect.
+func validatePlatformResourceCreateWith(r *types.LinuxContainerResources, caps oci.RDOMCaps) error {
+	if r == nil {
+		return nil
+	}
+	if r.MemoryLimitInBytes < 0 {
+		return fmt.Errorf("negative FreeBSD memory limit: %d", r.MemoryLimitInBytes)
+	}
+	if r.MemoryLimitInBytes > 0 && !caps.MemoryLimit {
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
+	return validateFreeBSDCPUBandwidth(r.CpuQuota, r.CpuPeriod, caps, true)
+}
