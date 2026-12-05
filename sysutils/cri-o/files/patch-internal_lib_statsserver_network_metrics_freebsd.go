--- internal/lib/statsserver/network_metrics_freebsd.go.orig
+++ internal/lib/statsserver/network_metrics_freebsd.go
@@ -47,12 +47,12 @@
 	cmd := exec.Command("netstat", args...)
 	out, err := cmd.Output()
 	if err != nil {
-		log.Errorf(ss.ctx, "failed to get network stats from %s: %w", sb.ID(), err)
+		log.Errorf(ss.ctx, "failed to get network stats from %s: %v", sb.ID(), err)
 		return nil
 	}
 	stats := Netstat{}
 	if err := json.Unmarshal(out, &stats); err != nil {
-		log.Errorf(ss.ctx, "failed to decode network stats from %s: %w", sb.ID(), err)
+		log.Errorf(ss.ctx, "failed to decode network stats from %s: %v", sb.ID(), err)
 		return nil
 	}
 
