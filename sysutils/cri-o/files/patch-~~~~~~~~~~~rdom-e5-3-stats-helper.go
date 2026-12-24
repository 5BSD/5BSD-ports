--- /dev/null
+++ internal/lib/statsserver/rdom_memory_stats_freebsd.go
@@ -0,0 +1,79 @@
+//go:build freebsd
+
+package statsserver
+
+import (
+	"time"
+
+	"github.com/cri-o/cri-o/internal/lib/sandbox"
+	"github.com/cri-o/cri-o/internal/oci"
+	"github.com/sirupsen/logrus"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// rdomMemoryStatus is a container's memory readback from its resource domain
+// (oci.Runtime.RDOMMemoryStatus); a variable so that the stats tests can answer
+// for the runtime.
+var rdomMemoryStatus = func(ss *StatsServer, c *oci.Container) (committed uint64, limit *uint64, enforced bool, err error) {
+	return ss.Runtime().RDOMMemoryStatus(c)
+}
+
+// criMemoryUsageWithRDOM uses the kernel's charged bytes for the working set
+// and computes headroom only when the runtime confirms a finite enforced limit.
+func criMemoryUsageWithRDOM(current *types.MemoryUsage, timestamp int64, committed uint64, limit *uint64) *types.MemoryUsage {
+	if current == nil {
+		current = &types.MemoryUsage{}
+	}
+	current.Timestamp = timestamp
+	current.WorkingSetBytes = &types.UInt64Value{Value: committed}
+	current.UsageBytes = &types.UInt64Value{Value: committed}
+	if limit != nil {
+		available := uint64(0)
+		if *limit > committed {
+			available = *limit - committed
+		}
+		current.AvailableBytes = &types.UInt64Value{Value: available}
+	}
+	return current
+}
+
+// applyRDOMMemory gives a container's CRI stats its resource domain's committed
+// bytes and headroom where the runtime enforces memory limits (E5-3, design
+// 4.3, 5.4, C24).  Both CRI stats paths (ListContainerStats through
+// updateContainerStats, ListPodSandboxStats through updateSandbox) call it, so
+// they never disagree (review 1 M1).  A failed readback withholds the memory
+// statistics (timestamp only) and logs a warning: an RSS value in a series of
+// committed bytes would read as a real change, so the two are never mixed.
+func (ss *StatsServer) applyRDOMMemory(c *oci.Container, cs *types.ContainerStats, timestamp int64) {
+	committed, limit, enforced, err := rdomMemoryStatus(ss, c)
+	switch {
+	case err != nil:
+		logrus.Warnf("Memory readback of container %s failed; its memory statistics are withheld: %v", c.ID(), err)
+		cs.Memory = &types.MemoryUsage{Timestamp: timestamp}
+	case enforced:
+		cs.Memory = criMemoryUsageWithRDOM(cs.Memory, timestamp, committed, limit)
+	}
+}
+
+// applyRDOMPodMemory gives the pod's own CRI memory statistics the pod domain's
+// committed bytes (the infra container's domain, which includes every
+// container of the pod) and, when the pod has a limit, its headroom (design
+// 5.4, K10).  Same withholding rule as applyRDOMMemory.
+func (ss *StatsServer) applyRDOMPodMemory(sb *sandbox.Sandbox, st *types.PodSandboxStats) {
+	infra := sb.InfraContainer()
+	if infra == nil || st.Linux == nil {
+		return
+	}
+	timestamp := time.Now().UnixNano()
+	if st.Linux.Memory != nil && st.Linux.Memory.Timestamp != 0 {
+		timestamp = st.Linux.Memory.Timestamp
+	}
+	committed, limit, enforced, err := rdomMemoryStatus(ss, infra)
+	switch {
+	case err != nil:
+		logrus.Warnf("Memory readback of pod %s failed; its memory statistics are withheld: %v", sb.ID(), err)
+		st.Linux.Memory = &types.MemoryUsage{Timestamp: timestamp}
+	case enforced:
+		st.Linux.Memory = criMemoryUsageWithRDOM(st.Linux.Memory, timestamp, committed, limit)
+	}
+}
