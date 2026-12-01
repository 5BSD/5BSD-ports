--- pkg/kubelet/cm/resource_policy_freebsd.go.orig
+++ pkg/kubelet/cm/resource_policy_freebsd.go
@@ -0,0 +1,39 @@
+//go:build freebsd
+
+package cm
+
+import "fmt"
+
+// Only static integer CPU placement is supported. Fractional CPU quota and
+// CPU shares remain runtime/kernel limitations; memory allocation policies are
+// also unavailable on FreeBSD.
+func validateFreeBSDResourcePolicies(c NodeConfig) error {
+	if c.PodPidsLimit > 0 {
+		return fmt.Errorf("FreeBSD pod PID limits are unavailable; podPidsLimit %d cannot be enforced", c.PodPidsLimit)
+	}
+	if c.CPUManagerPolicy != "" && c.CPUManagerPolicy != "none" && c.CPUManagerPolicy != "static" {
+		return fmt.Errorf("FreeBSD CPU manager policy %q is unavailable; use none or static", c.CPUManagerPolicy)
+	}
+	if len(c.CPUManagerPolicyOptions) != 0 {
+		return fmt.Errorf("FreeBSD CPU manager policy options are unavailable")
+	}
+	if !c.ReservedSystemCPUs.IsEmpty() && c.CPUManagerPolicy != "static" {
+		return fmt.Errorf("FreeBSD reservedSystemCPUs requires the static CPU manager policy")
+	}
+	if c.TopologyManagerPolicy != "" && c.TopologyManagerPolicy != "none" {
+		return fmt.Errorf("FreeBSD topology manager policy %q is unavailable; use none", c.TopologyManagerPolicy)
+	}
+	if c.TopologyManagerScope != "" && c.TopologyManagerScope != "container" {
+		return fmt.Errorf("FreeBSD topology manager scope %q is unavailable; use container", c.TopologyManagerScope)
+	}
+	if len(c.TopologyManagerPolicyOptions) != 0 {
+		return fmt.Errorf("FreeBSD topology manager policy options are unavailable")
+	}
+	if c.MemoryManagerPolicy != "" && c.MemoryManagerPolicy != "None" {
+		return fmt.Errorf("FreeBSD memory manager policy %q is unavailable; use None", c.MemoryManagerPolicy)
+	}
+	if len(c.MemoryManagerReservedMemory) != 0 {
+		return fmt.Errorf("FreeBSD memory manager reservations are unavailable")
+	}
+	return nil
+}
