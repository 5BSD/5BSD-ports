--- /dev/null
+++ internal/config/jail/memory_usage_freebsd_test.go
@@ -0,0 +1,18 @@
+package jail
+
+import "testing"
+
+func TestCRIMemoryUnknownFields(t *testing.T) {
+	for _, resident := range []uint64{0, 16 << 20} {
+		got := criMemoryUsage(racctToMemoryStats(map[string]uint64{"memoryuse": resident}), 123)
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
