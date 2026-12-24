--- internal/lib/statsserver/stats_server_freebsd.go
+++ internal/lib/statsserver/stats_server_freebsd.go
@@ -72,6 +72,7 @@
 		}
 		// Convert cgroups stats to CRI stats.
 		cStats := containerCRIStats(ctrStats, c, ctrStats.SystemNano)
+		ss.applyRDOMMemory(c, cStats, ctrStats.SystemNano)
 		ss.populateWritableLayer(cStats, c)
 
 		if oldcStats, ok := ss.ctrStats[c.ID()]; ok {
@@ -87,6 +88,7 @@
 		containerMetrics = append(containerMetrics, cMetrics)
 	}
 
+	ss.applyRDOMPodMemory(sb, sandboxStats)
 	sandboxStats.Linux.Containers = containerStats
 	sandboxMetrics.metric.ContainerMetrics = containerMetrics
 
@@ -128,6 +130,7 @@
 	}
 
 	cStats := containerCRIStats(cgstats, c, cgstats.SystemNano)
+	ss.applyRDOMMemory(c, cStats, cgstats.SystemNano)
 	ss.populateWritableLayer(cStats, c)
 
 	if oldcStats, ok := ss.ctrStats[c.ID()]; ok {
