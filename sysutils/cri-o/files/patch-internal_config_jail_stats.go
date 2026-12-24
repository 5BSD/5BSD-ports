--- internal/config/jail/stats.go.orig
+++ internal/config/jail/stats.go
@@ -56,7 +56,7 @@
 		uintptr(unsafe.Pointer(&buf[0])),
 		uintptr(len(buf)), 0, 0)
 	if errno != 0 {
-		return nil, fmt.Errorf("error calling rctl_get_racct with filter %s: %v", errno)
+		return nil, fmt.Errorf("error calling rctl_get_racct with filter %s: %w", filter, errno)
 	}
 	len := bytes.IndexByte(buf[:], byte(0))
 	entries := strings.Split(string(buf[:len]), ",")
@@ -85,12 +85,10 @@
 func racctToMemoryStats(entries map[string]uint64) *cgmgr.MemoryStats {
 	memory := &cgmgr.MemoryStats{}
 	if val, ok := entries["memoryuse"]; ok {
+		// RACCT memoryuse is resident memory, not virtual address space.
+		memory.Usage = val
 		memory.WorkingSetBytes = val
 		memory.RssBytes = val
-	}
-	if val, ok := entries["vmemoryuse"]; ok {
-		memory.Usage = val
-		memory.MaxUsage = val
 	}
 	return memory
 }
@@ -127,15 +125,7 @@
 		Timestamp:            now,
 		UsageCoreNanoSeconds: &types.UInt64Value{Value: cpu.TotalUsageNano},
 	}
-	stats.Memory = &types.MemoryUsage{
-		Timestamp:       now,
-		WorkingSetBytes: &types.UInt64Value{Value: memory.WorkingSetBytes},
-		RssBytes:        &types.UInt64Value{Value: memory.RssBytes},
-		PageFaults:      &types.UInt64Value{},
-		MajorPageFaults: &types.UInt64Value{},
-		UsageBytes:      &types.UInt64Value{Value: memory.MaxUsage},
-		AvailableBytes:  &types.UInt64Value{},
-	}
+	stats.Memory = criMemoryUsage(memory, now)
 	if val, ok := entries["maxproc"]; ok {
 		stats.Process = &types.ProcessUsage{
 			Timestamp:    now,
@@ -143,6 +133,17 @@
 		}
 	}
 	return nil
+}
+
+// RACCT supplies resident usage, but no fault counts or enforced memory headroom.
+// Leave unavailable CRI fields absent instead of reporting measured zeroes.
+func criMemoryUsage(memory *cgmgr.MemoryStats, now int64) *types.MemoryUsage {
+	return &types.MemoryUsage{
+		Timestamp:       now,
+		WorkingSetBytes: &types.UInt64Value{Value: memory.WorkingSetBytes},
+		RssBytes:        &types.UInt64Value{Value: memory.RssBytes},
+		UsageBytes:      &types.UInt64Value{Value: memory.Usage},
+	}
 }
 
 func PopulateNetworkUsage(jailName string, sandboxStats *types.PodSandboxStats) error {
