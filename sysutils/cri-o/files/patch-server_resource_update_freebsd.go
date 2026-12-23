--- /dev/null
+++ server/resource_update_freebsd.go
@@ -0,0 +1,85 @@
+package server
+
+import (
+	"fmt"
+
+	"github.com/cri-o/cri-o/internal/oci"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// validatePlatformResourceUpdate rejects fields lost by toOCIResources on
+// FreeBSD. Returning success for them would acknowledge unapplied limits.
+// Fields preserved by the conversion remain the selected runtime's decision.
+//
+// validatePlatformResourceUpdate is the strict form (no resource control is
+// enforced); validatePlatformResourceUpdateWith accepts what the runtime
+// enforces (E5-1: the CPU quota and period).
+func validatePlatformResourceUpdate(r *types.LinuxContainerResources, windows *types.WindowsContainerResources) error {
+	return validatePlatformResourceUpdateWith(r, windows, oci.RDOMCaps{})
+}
+
+func validatePlatformResourceUpdateWith(r *types.LinuxContainerResources, windows *types.WindowsContainerResources, caps oci.RDOMCaps) error {
+	if windows != nil {
+		return fmt.Errorf("Windows resource updates are unsupported on FreeBSD")
+	}
+	if r == nil {
+		return nil
+	}
+	switch {
+	case r.GetOomScoreAdj() != 0:
+		return fmt.Errorf("OOM-score resource updates are unsupported on FreeBSD")
+	case len(r.GetHugepageLimits()) != 0:
+		return fmt.Errorf("hugepage resource updates are unsupported on FreeBSD")
+	case len(r.GetUnified()) != 0:
+		return fmt.Errorf("unified cgroup resource updates are unsupported on FreeBSD")
+	case r.MemoryLimitInBytes < 0:
+		return fmt.Errorf("negative FreeBSD memory limit: %d", r.MemoryLimitInBytes)
+	case r.MemoryLimitInBytes > 0 && !caps.MemoryLimit:
+		return fmt.Errorf("FreeBSD hard memory limits are unsupported")
+	case r.GetMemorySwapLimitInBytes() != 0:
+		return fmt.Errorf("memory-swap resource updates are unsupported on FreeBSD")
+	case r.GetCpusetMems() != "":
+		return fmt.Errorf("NUMA memory-node affinity updates are unsupported on FreeBSD")
+	case r.GetCpuShares() != 0 && r.GetCpuShares() != 2:
+		return fmt.Errorf("FreeBSD CPU weight enforcement is unsupported")
+	}
+	// Zero quota and zero period are "no change" on update; the runtime
+	// resolves them against the live domain.
+	return validateFreeBSDCPUBandwidth(r.GetCpuQuota(), r.GetCpuPeriod(), caps, false)
+}
+
+// Pod resource updates may carry an unchanged, already-acknowledged memory
+// value while changing CPU. The sandbox transaction separately verifies that
+// the effective RSS limit matches persisted state before applying anything.
+func validatePlatformPodResourceInputs(r *types.LinuxContainerResources, windows *types.WindowsContainerResources) error {
+	if r == nil {
+		if windows != nil {
+			return fmt.Errorf("Windows resource updates are unsupported on FreeBSD")
+		}
+		return nil
+	}
+	if windows != nil {
+		return fmt.Errorf("Windows resource updates are unsupported on FreeBSD")
+	}
+	switch {
+	case r.GetOomScoreAdj() != 0:
+		return fmt.Errorf("OOM-score resource updates are unsupported on FreeBSD")
+	case len(r.GetHugepageLimits()) != 0:
+		return fmt.Errorf("hugepage resource updates are unsupported on FreeBSD")
+	case len(r.GetUnified()) != 0:
+		return fmt.Errorf("unified cgroup resource updates are unsupported on FreeBSD")
+	case r.GetMemorySwapLimitInBytes() != 0:
+		return fmt.Errorf("memory-swap resource updates are unsupported on FreeBSD")
+	case r.GetCpusetMems() != "":
+		return fmt.Errorf("NUMA memory-node affinity updates are unsupported on FreeBSD")
+	case r.GetCpuShares() != 0 && r.GetCpuShares() != 2:
+		return fmt.Errorf("FreeBSD CPU weight enforcement is unsupported")
+	case r.GetCpuQuota() < -1:
+		return fmt.Errorf("invalid FreeBSD CPU quota: %d", r.GetCpuQuota())
+	case r.GetCpuQuota() > 0:
+		return fmt.Errorf("FreeBSD CPU quota enforcement is unsupported")
+	case r.GetCpuPeriod() != 0 && r.GetCpuPeriod() != 100000:
+		return fmt.Errorf("FreeBSD CPU period enforcement is unsupported")
+	}
+	return nil
+}
