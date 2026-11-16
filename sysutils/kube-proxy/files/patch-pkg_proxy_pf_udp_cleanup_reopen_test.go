--- pkg/proxy/pf/udp_cleanup_reopen_test.go.orig
+++ pkg/proxy/pf/udp_cleanup_reopen_test.go
@@ -0,0 +1,52 @@
+package pf
+
+import (
+	"errors"
+	"reflect"
+	"testing"
+)
+
+func TestUDPCleanupReopenPreservesAccountingAndBackoff(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, func() (string, error) { return *observed, nil })
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err = j.finishUDPCleanup(a, 2, true); err != nil {
+		t.Fatal(err)
+	}
+	before := cloneUDPData(j.data)
+	retry := j.cleanupRetry[udpCleanupRetryKey(old.Anchor, old.Revision.Token)]
+	if err = j.reopenUDPCleanupObservation(old.Anchor, old.Revision.Token); err != nil {
+		t.Fatal(err)
+	}
+	w := before.Anchors[old.Anchor].Cleanup[old.Revision.Token]
+	w.Scanned = false
+	before.Anchors[old.Anchor].Cleanup[old.Revision.Token] = w
+	if !reflect.DeepEqual(before, j.data) || j.cleanupRetry[udpCleanupRetryKey(old.Anchor, old.Revision.Token)] != retry {
+		t.Fatal("reopen changed accounting/policy/backoff")
+	}
+	writes := 0
+	j.persist = func([]byte) error { writes++; return nil }
+	if err = j.reopenUDPCleanupObservation(old.Anchor, old.Revision.Token); err != nil || writes != 0 {
+		t.Fatal("already pending observation rewrote journal")
+	}
+}
+func TestUDPCleanupReopenUncertainSave(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, func() (string, error) { return *observed, nil })
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err = j.reopenUDPCleanupObservation(old.Anchor, old.Revision.Token); err == nil {
+		t.Fatal("inflight observation reopened")
+	}
+	if err = j.finishUDPCleanup(a, 1, true); err != nil {
+		t.Fatal(err)
+	}
+	before := cloneUDPData(j.data)
+	j.persist = func([]byte) error { return errors.New("sync failed") }
+	if err = j.reopenUDPCleanupObservation(old.Anchor, old.Revision.Token); err == nil || !j.blocked || !reflect.DeepEqual(before, j.data) {
+		t.Fatal("uncertain reopen mutated receipt or remained usable")
+	}
+}
