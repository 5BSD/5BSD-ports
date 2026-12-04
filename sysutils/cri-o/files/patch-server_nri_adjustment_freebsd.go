--- server/nri-api.go
+++ server/nri-api.go
@@ -121,5 +121,10 @@
 	if adjust == nil {
 		return nil
 	}
+	if runtime.GOOS == "freebsd" {
+		if err := validateFreeBSDNRIAdjustment(adjust); err != nil {
+			return err
+		}
+	}
 
 	wrapgen := nrigen.SpecGenerator(specgen,
--- /dev/null
+++ server/nri_resource_freebsd.go
@@ -0,0 +1,72 @@
+package server
+
+import (
+	"fmt"
+
+	nriapi "github.com/containerd/nri/pkg/api"
+)
+
+func validateFreeBSDNRIAdjustment(adjust *nriapi.ContainerAdjustment) error {
+	if adjust == nil || adjust.GetLinux() == nil {
+		return nil
+	}
+	linux := adjust.GetLinux()
+	if score := linux.GetOomScoreAdj(); score != nil && score.Value != 0 {
+		return fmt.Errorf("NRI OOM-score adjustment is unsupported on FreeBSD")
+	}
+	if len(linux.GetDevices()) != 0 {
+		return fmt.Errorf("NRI device mappings are unsupported on FreeBSD")
+	}
+	if linux.GetCgroupsPath() != "" {
+		return fmt.Errorf("NRI cgroup paths are unsupported on FreeBSD")
+	}
+	if linux.GetMemoryPolicy() != nil {
+		return fmt.Errorf("NRI NUMA memory policy is unsupported on FreeBSD")
+	}
+	if linux.GetScheduler() != nil {
+		return fmt.Errorf("NRI scheduler adjustment is unsupported on FreeBSD")
+	}
+	if linux.GetIoPriority() != nil {
+		return fmt.Errorf("NRI I/O priority adjustment is unsupported on FreeBSD")
+	}
+	if linux.GetRdt() != nil {
+		return fmt.Errorf("NRI RDT adjustment is unsupported on FreeBSD")
+	}
+	return validateFreeBSDNRIResources(linux.GetResources())
+}
+
+func validateFreeBSDNRIResources(r *nriapi.LinuxResources) error {
+	if r == nil {
+		return nil
+	}
+	if m := r.GetMemory(); m != nil && (m.Limit != nil || m.Reservation != nil ||
+		m.Swap != nil || m.Kernel != nil || m.KernelTcp != nil || m.Swappiness != nil ||
+		m.DisableOomKiller != nil || m.UseHierarchy != nil) {
+		return fmt.Errorf("NRI memory controls are unsupported on FreeBSD")
+	}
+	if c := r.GetCpu(); c != nil {
+		if c.Shares != nil && c.Shares.Value != 2 {
+			return fmt.Errorf("NRI CPU weight enforcement is unsupported on FreeBSD")
+		}
+		if c.Quota != nil && c.Quota.Value != -1 {
+			return fmt.Errorf("NRI CPU quota enforcement is unsupported on FreeBSD")
+		}
+		if c.Period != nil && c.Period.Value != 100000 {
+			return fmt.Errorf("NRI CPU period enforcement is unsupported on FreeBSD")
+		}
+		if c.RealtimeRuntime != nil || c.RealtimePeriod != nil {
+			return fmt.Errorf("NRI realtime CPU controls are unsupported on FreeBSD")
+		}
+		if c.Mems != "" {
+			return fmt.Errorf("NRI NUMA memory-node affinity is unsupported on FreeBSD")
+		}
+	}
+	if p := r.GetPids(); p != nil && p.Limit != -1 {
+		return fmt.Errorf("NRI PID limits are unsupported on FreeBSD")
+	}
+	if r.BlockioClass != nil || r.RdtClass != nil || len(r.GetDevices()) != 0 ||
+		len(r.GetHugepageLimits()) != 0 || len(r.GetUnified()) != 0 {
+		return fmt.Errorf("NRI container resource controls are unsupported on FreeBSD")
+	}
+	return nil
+}
