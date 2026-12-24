--- /dev/null
+++ internal/config/cgmgr/memory_racct_freebsd_test.go
@@ -0,0 +1,12 @@
+package cgmgr
+
+import "testing"
+
+func TestResidentMemoryDoesNotReportVirtualReservationsAsPeak(t *testing.T) {
+	for _, virtual := range []uint64{0, 1 << 30, 1 << 40} {
+		got := memoryStatsFromRacct(map[string]uint64{"memoryuse": 16 << 20, "vmemoryuse": virtual})
+		if got.Usage.Usage != 16<<20 || got.Usage.MaxUsage != 0 {
+			t.Fatalf("virtual=%d: incorrect resident accounting: %+v", virtual, got)
+		}
+	}
+}
