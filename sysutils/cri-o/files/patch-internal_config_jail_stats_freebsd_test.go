--- /dev/null
+++ internal/config/jail/stats_freebsd_test.go
@@ -0,0 +1,12 @@
+package jail
+
+import "testing"
+
+func TestSandboxMemoryUsesResidentBytes(t *testing.T) {
+	for _, virtual := range []uint64{0, 1 << 30, 1 << 40} {
+		got := racctToMemoryStats(map[string]uint64{"memoryuse": 16 << 20, "vmemoryuse": virtual})
+		if got.Usage != 16<<20 || got.RssBytes != 16<<20 || got.WorkingSetBytes != 16<<20 || got.MaxUsage != 0 {
+			t.Fatalf("virtual=%d: incorrect sandbox memory accounting: %+v", virtual, got)
+		}
+	}
+}
