--- pkg/proxy/pf/udp_integration_test.go.orig
+++ pkg/proxy/pf/udp_integration_test.go
@@ -0,0 +1,70 @@
+package pf
+
+import (
+	"context"
+	"errors"
+	"testing"
+)
+
+// Exercise actual journal/selector/planner/encoder contracts together. No native
+// session is opened: explicit outcomes model the bridge result boundary only.
+func TestUDPIntegratedCleanupPlanPersistsAcknowledgedPrefix(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, func() (string, error) { return *observed, nil })
+	if err != nil {
+		t.Fatal(err)
+	}
+	rows := []udpObservedState{selectionState(), selectionState()}
+	rows[1].ID = 2
+	calls := 0
+	plan, err := planUDPCleanup(context.Background(), []udpPlanWork{{Current: a.Current, Retired: a.Old}}, 2, udpConditionalDelete, 0, plannerSnapshot(rows, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if calls != 1 || plan.Requests != 2 {
+		t.Fatal("shared inventory contract broken")
+	}
+	deleted, complete := finishUDPPlannedWork(plan.Work[0], []udpConditionalOutcome{udpConditionalDeleted, udpConditionalUnknown}, errors.New("second ioctl failed"))
+	if err = j.finishUDPCleanup(a, deleted, complete); err != nil {
+		t.Fatal(err)
+	}
+	w := j.data.Anchors[a.Anchor].Cleanup[a.Retired]
+	if w.Deleted != 1 || w.Scanned || w.Inflight {
+		t.Fatalf("partial result lost or falsely complete: %+v", w)
+	}
+}
+
+func TestUDPIntegratedDeletedServiceUsesNoRulesFence(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	read := func() (string, error) { return *observed, nil }
+	prepare := func(rev udpRevision) (udpInstalledPolicy, error) {
+		return newUDPAbsentPolicy(j.data.Boot, old.Anchor, rev, udpIntentFingerprint)
+	}
+	if err := j.applyWithUDPPolicy(old.Anchor, old.Revision.UID, canonicalUDPRules(""), prepare, read, func(rules string) error { *observed = rules; return nil }); err != nil {
+		t.Fatal(err)
+	}
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	calls := 0
+	plan, err := planUDPCleanup(context.Background(), []udpPlanWork{{Current: a.Current, Retired: a.Old}}, 2, udpConditionalDelete, 0, plannerSnapshot([]udpObservedState{selectionState()}, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	b := plan.Work[0].Batch
+	if !b.NoRules || b.Generation != "" || b.RetiredOwner != old.Revision.Token || a.Against == "" {
+		t.Fatal("durable tombstone identity confused with PF generation")
+	}
+	deleted, complete := finishUDPPlannedWork(plan.Work[0], []udpConditionalOutcome{udpConditionalAbsent}, nil)
+	if deleted != 0 || !complete {
+		t.Fatal("ABSENT wrongly counted as deletion or scan incomplete")
+	}
+	if err = j.finishUDPCleanup(a, deleted, complete); err != nil {
+		t.Fatal(err)
+	}
+	w := j.data.Anchors[a.Anchor].Cleanup[a.Retired]
+	if w.Deleted != 0 || !w.Scanned {
+		t.Fatal("scan receipt is not an acknowledged deletion receipt")
+	}
+}
