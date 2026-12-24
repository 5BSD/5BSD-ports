--- /dev/null
+++ internal/config/cgmgr/memory_racct_freebsd.go
@@ -0,0 +1,9 @@
+package cgmgr
+
+import "github.com/cri-o/cri-o/internal/lib/stats"
+
+// memoryStatsFromRacct reports resident bytes. vmemoryuse measures address-space
+// reservations, not current or peak physical use, so it must not populate MaxUsage.
+func memoryStatsFromRacct(entries map[string]uint64) stats.MemoryStats {
+	return stats.MemoryStats{Usage: stats.MemoryData{Usage: entries["memoryuse"]}}
+}
