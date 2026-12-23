--- internal/lib/statsserver/stats_server_freebsd.go.orig
+++ internal/lib/statsserver/stats_server_freebsd.go
@@ -128,2 +128,7 @@
 	cStats := containerCRIStats(cgstats, c, cgstats.SystemNano)
+	if committed, limit, enforced, err := c.RDOMMemoryStatus(); err != nil {
+		logrus.Debugf("failed to read memory resource status for %s: %v", c.ID(), err)
+	} else if enforced {
+		cStats.Memory = criMemoryUsageWithRDOM(cStats.Memory, cgstats.SystemNano, committed, limit)
+	}
 	ss.populateWritableLayer(cStats, c)
