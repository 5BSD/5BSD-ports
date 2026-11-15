--- /dev/null
+++ internal/lib/statsserver/memory_usage_freebsd_test.go
@@ -0,0 +1,21 @@
+package statsserver
+
+import (
+	"github.com/cri-o/cri-o/internal/lib/stats"
+	"testing"
+)
+
+func TestCRIResidentMemoryFields(t *testing.T) {
+	for _, resident := range []uint64{0, 16 << 20} {
+		got := criMemStats(&stats.MemoryStats{Usage: stats.MemoryData{Usage: resident}}, 123)
+		if got.Timestamp != 123 || got.GetUsageBytes().GetValue() != resident || got.GetRssBytes().GetValue() != resident || got.GetWorkingSetBytes().GetValue() != resident {
+			t.Fatalf("resident=%d: %+v", resident, got)
+		}
+		if got.UsageBytes == nil || got.RssBytes == nil || got.WorkingSetBytes == nil {
+			t.Fatal("known zero must remain present")
+		}
+		if got.AvailableBytes != nil || got.PageFaults != nil || got.MajorPageFaults != nil {
+			t.Fatal("unknown memory counters reported as measured")
+		}
+	}
+}
