--- /dev/null
+++ server/resource_update_freebsd.go
@@ -0,0 +1,29 @@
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
+	case r.GetMemorySwapLimitInBytes() != 0:
+		return fmt.Errorf("memory-swap resource updates are unsupported on FreeBSD")
+	}
+	return nil
+}
