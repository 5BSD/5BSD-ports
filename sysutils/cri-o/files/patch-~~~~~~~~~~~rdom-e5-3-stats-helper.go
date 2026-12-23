--- /dev/null
+++ internal/lib/statsserver/rdom_memory_stats_freebsd.go
@@ -0,0 +1,22 @@
+//go:build freebsd
+
+package statsserver
+
+import types "k8s.io/cri-api/pkg/apis/runtime/v1"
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
+		if *limit > committed { available = *limit - committed }
+		current.AvailableBytes = &types.UInt64Value{Value: available}
+	}
+	return current
+}
