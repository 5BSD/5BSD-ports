--- internal/config/cgmgr/cgmgr_freebsd.go.orig
+++ internal/config/cgmgr/cgmgr_freebsd.go
@@ -49,7 +49,7 @@
 		uintptr(unsafe.Pointer(&buf[0])),
 		uintptr(len(buf)), 0, 0)
 	if errno != 0 {
-		return nil, fmt.Errorf("error calling rctl_get_racct with filter %s: %v", errno)
+		return nil, fmt.Errorf("error calling rctl_get_racct with filter %s: %w", filter, errno)
 	}
 	len := bytes.IndexByte(buf[:], byte(0))
 	entries := strings.Split(string(buf[:len]), ",")
@@ -119,12 +119,7 @@
 		// metrics-server happy - it treats zero cpu usage as a failure
 		res.CpuStats.CpuUsage.TotalUsage = val*1000000000 + 1
 	}
-	if val, ok := entries["memoryuse"]; ok {
-		res.MemoryStats.Usage.Usage = val
-	}
-	if val, ok := entries["vmemoryuse"]; ok {
-		res.MemoryStats.Usage.MaxUsage = val
-	}
+	res.MemoryStats = memoryStatsFromRacct(entries)
 
 	return res, nil
 }
