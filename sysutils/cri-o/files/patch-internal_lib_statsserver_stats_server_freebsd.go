--- internal/lib/statsserver/stats_server_freebsd.go.orig
+++ internal/lib/statsserver/stats_server_freebsd.go
@@ -327,6 +327,8 @@
 	return &types.MemoryUsage{
 		Timestamp:       systemNano,
 		WorkingSetBytes: &types.UInt64Value{Value: memStats.Usage.Usage},
+		UsageBytes:      &types.UInt64Value{Value: memStats.Usage.Usage},
+		RssBytes:        &types.UInt64Value{Value: memStats.Usage.Usage},
 	}
 }
 
