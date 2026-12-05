--- /dev/null
+++ pkg/kubelet/cm/resource_policy_freebsd.go
@@ -0,0 +1,39 @@
+//go:build freebsd
+
+package cm
+
+import "fmt"
+
+// The current FreeBSD manager is not wired to CPU/memory allocation,
+// checkpoints or topology admission. Reject requests instead of acknowledging
+// an inactive policy. Topology reporting alone does not enable these policies.
+func validateFreeBSDResourcePolicies(c NodeConfig) error {
+	if c.PodPidsLimit > 0 {
+		return fmt.Errorf("FreeBSD pod PID limits are unavailable; podPidsLimit %d cannot be enforced", c.PodPidsLimit)
+	}
+	if !c.ReservedSystemCPUs.IsEmpty() {
+		return fmt.Errorf("FreeBSD reservedSystemCPUs is unavailable: the current CPU manager does not exclude reserved CPUs from workloads")
+	}
+	if c.CPUManagerPolicy != "" && c.CPUManagerPolicy != "none" {
+		return fmt.Errorf("FreeBSD CPU manager policy %q is unavailable: allocation/reconciliation and hard resource enforcement are not implemented; use none", c.CPUManagerPolicy)
+	}
+	if len(c.CPUManagerPolicyOptions) != 0 {
+		return fmt.Errorf("FreeBSD CPU manager policy options are unavailable")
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
