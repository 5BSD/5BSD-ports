--- pkg/proxy/pf/udp_cleanup_reopen.go.orig
+++ pkg/proxy/pf/udp_cleanup_reopen.go
@@ -0,0 +1,26 @@
+package pf
+
+import "fmt"
+
+// Re-open an observation without treating it as quiescence/deletion proof.
+// Caller still uses begin's fresh readback, inventory and monotonic backoff.
+func (j *udpJournal) reopenUDPCleanupObservation(anchor, retired string) error {
+	if j.blocked || j.data.Version != 2 {
+		return fmt.Errorf("cleanup journal unavailable")
+	}
+	r := j.data.Anchors[anchor]
+	if r == nil || r.Active < 0 || r.Pending != -1 {
+		return fmt.Errorf("no stable active cleanup view")
+	}
+	w, ok := r.Cleanup[retired]
+	if !ok || w.Against != r.History[r.Active].Token || w.Inflight {
+		return fmt.Errorf("cleanup observation unavailable/inflight")
+	}
+	if !w.Scanned {
+		return nil
+	}
+	next := cloneUDPData(j.data)
+	w.Scanned = false
+	next.Anchors[anchor].Cleanup[retired] = w
+	return j.save(next)
+}
