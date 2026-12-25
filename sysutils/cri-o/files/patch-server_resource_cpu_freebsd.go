--- /dev/null
+++ server/resource_cpu_freebsd.go
@@ -0,0 +1,43 @@
+package server
+
+import (
+	"fmt"
+
+	"github.com/cri-o/cri-o/internal/oci"
+)
+
+// CRI and OCI carry the CPU quota and period in microseconds.  The kernel
+// limits are 1 ms to 1 s for the period and at least 1 ms for the quota
+// (rdom.4); the quota is checked here so a value the kernel would refuse is
+// rejected before any image or storage work.
+const (
+	freeBSDCPUQuotaMinUs  = 1000
+	freeBSDCPUPeriodMinUs = 1000
+	freeBSDCPUPeriodMaxUs = 1000000
+	// CRI-O's neutral period: no effect without a finite quota.
+	freeBSDCPUPeriodNeutralUs = 100000
+)
+
+// validateFreeBSDCPUBandwidth is the one rule for CPU quota and period on
+// create and update (design 2.2).  Without caps.CPUQuota it is the rule of the
+// releases before E5-1: unlimited or no quota and the neutral period only.
+// With it a positive quota and a period in range are accepted.  On create a
+// finite quota needs an explicit period; on update zero is "no change" and the
+// runtime resolves it against the live domain.
+func validateFreeBSDCPUBandwidth(quota, period int64, caps oci.RDOMCaps, creating bool) error {
+	switch {
+	case quota < -1:
+		return fmt.Errorf("invalid FreeBSD CPU quota: %d", quota)
+	case quota > 0 && !caps.CPUQuota:
+		return fmt.Errorf("FreeBSD CPU quota enforcement is unsupported")
+	case quota > 0 && quota < freeBSDCPUQuotaMinUs:
+		return fmt.Errorf("invalid FreeBSD CPU quota: %d (minimum %d microseconds)", quota, freeBSDCPUQuotaMinUs)
+	case !caps.CPUQuota && period != 0 && period != freeBSDCPUPeriodNeutralUs:
+		return fmt.Errorf("FreeBSD CPU period enforcement is unsupported")
+	case period < 0 || (period != 0 && (period < freeBSDCPUPeriodMinUs || period > freeBSDCPUPeriodMaxUs)):
+		return fmt.Errorf("invalid FreeBSD CPU period: %d (%d to %d microseconds)", period, freeBSDCPUPeriodMinUs, freeBSDCPUPeriodMaxUs)
+	case creating && quota > 0 && period == 0:
+		return fmt.Errorf("FreeBSD CPU quota needs an explicit CPU period")
+	}
+	return nil
+}
