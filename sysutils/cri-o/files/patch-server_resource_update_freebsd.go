--- /dev/null
+++ server/resource_update_freebsd.go
@@ -0,0 +1,77 @@
+package server
+
+import (
+	"fmt"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// validatePlatformResourceUpdate rejects fields lost by toOCIResources on
+// FreeBSD. Returning success for them would acknowledge unapplied limits.
+// Fields preserved by the conversion remain the selected runtime's decision.
+func validatePlatformResourceUpdate(r *types.LinuxContainerResources, windows *types.WindowsContainerResources) error {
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
+	case r.MemoryLimitInBytes != 0:
+		return fmt.Errorf("hard memory-limit updates are unsupported on FreeBSD")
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
