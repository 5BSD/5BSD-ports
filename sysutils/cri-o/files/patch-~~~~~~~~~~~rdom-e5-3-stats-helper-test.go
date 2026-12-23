--- /dev/null
+++ internal/lib/statsserver/rdom_memory_stats_freebsd_test.go
@@ -0,0 +1,30 @@
+//go:build freebsd
+
+package statsserver
+
+import (
+	"testing"
+
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+func TestRDOMMemoryUsageHasCommittedBytesAndFiniteHeadroom(t *testing.T) {
+	limit := uint64(64 << 20)
+	got := criMemoryUsageWithRDOM(&types.MemoryUsage{RssBytes: &types.UInt64Value{Value: 12}}, 123, 40<<20, &limit)
+	if got.Timestamp != 123 || got.GetUsageBytes().GetValue() != 40<<20 || got.GetWorkingSetBytes().GetValue() != 40<<20 {
+		t.Fatalf("committed usage not reported: %+v", got)
+	}
+	if got.GetRssBytes().GetValue() != 12 || got.GetAvailableBytes().GetValue() != 24<<20 {
+		t.Fatalf("resident or available bytes wrong: %+v", got)
+	}
+}
+
+func TestRDOMMemoryUsageOmitsUnlimitedHeadroom(t *testing.T) {
+	got := criMemoryUsageWithRDOM(nil, 123, 40<<20, nil)
+	if got.GetUsageBytes().GetValue() != 40<<20 || got.GetWorkingSetBytes().GetValue() != 40<<20 {
+		t.Fatalf("committed usage not reported: %+v", got)
+	}
+	if got.AvailableBytes != nil {
+		t.Fatalf("unlimited memory reported finite headroom: %+v", got.AvailableBytes)
+	}
+}
