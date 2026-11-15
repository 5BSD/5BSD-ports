--- internal/lib/statsserver/memory_metrics_freebsd.go.orig
+++ internal/lib/statsserver/memory_metrics_freebsd.go
@@ -28,15 +28,7 @@
 				}}
 			},
 		},
-		{
-			desc: containerMemoryMaxUsageBytes,
-			valueFunc: func() metricValues {
-				return metricValues{{
-					value:      mem.Usage.MaxUsage,
-					metricType: types.MetricType_GAUGE,
-				}}
-			},
-		},
+		// RACCT does not provide a resident-memory high-water mark. Omit it.
 		{
 			desc: containerMemoryWorkingSetBytes,
 			valueFunc: func() metricValues {
