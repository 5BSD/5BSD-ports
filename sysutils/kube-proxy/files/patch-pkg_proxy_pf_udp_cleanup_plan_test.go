--- pkg/proxy/pf/udp_cleanup_plan_test.go.orig
+++ pkg/proxy/pf/udp_cleanup_plan_test.go
@@ -0,0 +1,260 @@
+package pf
+
+import (
+	"context"
+	"errors"
+	"fmt"
+	"net/netip"
+	"strings"
+	"testing"
+)
+
+func plannerWork(token string) udpPlanWork {
+	return udpPlanWork{Current: selectionPolicy("f"), Retired: selectionPolicy(token, "10.244.1.8:8080")}
+}
+func plannerSnapshot(rows []udpObservedState, calls *int) func(context.Context) (udpPlanInventory, error) {
+	return func(context.Context) (udpPlanInventory, error) {
+		*calls++
+		return udpPlanInventory{States: rows, Complete: true, LocalCreator: 2}, nil
+	}
+}
+func TestUDPCleanupPlanSharedInventoryAndOwners(t *testing.T) {
+	calls := 0
+	work := []udpPlanWork{plannerWork("a"), plannerWork("b")}
+	plan, err := planUDPCleanup(context.Background(), work, 2, udpConditionalDelete, 0, plannerSnapshot([]udpObservedState{selectionState()}, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if calls != 1 || plan.Rows != 1 || plan.Checks != 2 || plan.Requests != 2 {
+		t.Fatalf("unexpected shared scan %+v calls%d", plan, calls)
+	}
+	for i, w := range plan.Work {
+		if !w.ScanComplete || len(w.Batch.States) != 1 || w.Batch.RetiredOwner != work[i].Retired.Revision.Token || w.Batch.Generation != work[i].Current.Revision.Token {
+			t.Fatalf("owner/fence grouping lost %+v", w)
+		}
+	}
+}
+func TestUDPCleanupPlanBudgetRetainsUnfinishedWork(t *testing.T) {
+	rows := make([]udpObservedState, 65)
+	for i := range rows {
+		rows[i] = selectionState()
+		rows[i].ID = uint64(i + 1)
+	}
+	calls := 0
+	plan, err := planUDPCleanup(context.Background(), []udpPlanWork{plannerWork("a")}, 2, udpConditionalDelete, 0, plannerSnapshot(rows, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if calls != 1 || plan.Requests != 64 || len(plan.Work[0].Batch.States) != 64 || plan.Work[0].ScanComplete {
+		t.Fatalf("budget lost %+v", plan)
+	}
+	outcomes := make([]udpConditionalOutcome, 64)
+	for i := range outcomes {
+		outcomes[i] = udpConditionalDeleted
+	}
+	deleted, complete := finishUDPPlannedWork(plan.Work[0], outcomes, nil)
+	if deleted != 64 || complete {
+		t.Fatal("partial snapshot falsely completed or lost acknowledged deletion")
+	}
+}
+func TestUDPCleanupPlanIrrelevantAndUnsupportedRows(t *testing.T) {
+	for _, tc := range []struct {
+		name     string
+		change   func(*udpObservedState)
+		complete bool
+	}{
+		{"tcp", func(s *udpObservedState) { s.Protocol = 6 }, true},
+		{"unrelated-ipv6", func(s *udpObservedState) { s.Wire.Address[1] = netip.MustParseAddrPort("[fd00::1]:80") }, true},
+		{"unrelated-out", func(s *udpObservedState) { s.Direction = 2 }, true},
+		{"related-out", func(s *udpObservedState) {
+			s.Direction = 2
+			s.Stack.Address[0] = s.Wire.Address[1]
+			s.Wire.Address[0] = s.Stack.Address[1]
+		}, false},
+		{"unknown-backend", func(s *udpObservedState) { s.Stack.Address[1] = netip.MustParseAddrPort("10.244.1.99:8080") }, true},
+		{"foreign-creator", func(s *udpObservedState) { s.Creator = 99 }, true},
+		{"related-snat", func(s *udpObservedState) { s.Stack.Address[0] = netip.MustParseAddrPort("172.30.55.2:41000") }, false},
+		{"malformed-backend", func(s *udpObservedState) { s.Stack.Address[1] = netip.AddrPort{} }, false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			s := selectionState()
+			tc.change(&s)
+			calls := 0
+			plan, err := planUDPCleanup(context.Background(), []udpPlanWork{plannerWork("a")}, 2, udpConditionalDelete, 0, plannerSnapshot([]udpObservedState{s}, &calls))
+			if err != nil {
+				t.Fatal(err)
+			}
+			if plan.Requests != 0 || plan.Work[0].ScanComplete != tc.complete {
+				t.Fatalf("unexpected relevance %+v", plan)
+			}
+		})
+	}
+}
+func TestUDPCleanupPlanErrorsNeverComplete(t *testing.T) {
+	for _, tc := range []struct {
+		name      string
+		inventory func(context.Context) (udpPlanInventory, error)
+	}{
+		{"error", func(context.Context) (udpPlanInventory, error) {
+			return udpPlanInventory{}, errors.New("inventory failed")
+		}},
+		{"truncated", func(context.Context) (udpPlanInventory, error) {
+			return udpPlanInventory{States: []udpObservedState{selectionState()}}, nil
+		}},
+		{"duplicate", func(context.Context) (udpPlanInventory, error) {
+			return udpPlanInventory{States: []udpObservedState{selectionState(), selectionState()}, Complete: true, LocalCreator: 2}, nil
+		}},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			p, err := planUDPCleanup(context.Background(), []udpPlanWork{plannerWork("a")}, 2, udpConditionalDelete, 0, tc.inventory)
+			if err == nil || p.Requests != 0 || p.Work[0].ScanComplete || len(p.Work[0].Batch.States) != 0 {
+				t.Fatalf("bad error result %+v %v", p, err)
+			}
+		})
+	}
+	ctx, cancel := context.WithCancel(context.Background())
+	cancel()
+	calls := 0
+	if _, err := planUDPCleanup(ctx, []udpPlanWork{plannerWork("a")}, 2, udpConditionalDelete, 0, plannerSnapshot(nil, &calls)); err == nil || calls != 0 {
+		t.Fatal("cancelled plan enumerated")
+	}
+}
+func TestUDPCleanupPlanAbsentAndCurrentEligibility(t *testing.T) {
+	w := plannerWork("a")
+	absent, err := newUDPAbsentPolicy(w.Current.Boot, w.Current.Anchor, udpRevision{UID: "uid1", Token: "k8s-udp-" + strings.Repeat("b", 32), Rules: canonicalUDPRules("")}, ruleFingerprint(""))
+	if err != nil {
+		t.Fatal(err)
+	}
+	w.Current = absent
+	calls := 0
+	p, err := planUDPCleanup(context.Background(), []udpPlanWork{w}, 2, udpConditionalDelete, 0, plannerSnapshot([]udpObservedState{selectionState()}, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if p.Requests != 1 || !p.Work[0].Batch.NoRules || p.Work[0].Batch.Generation != "" {
+		t.Fatal("tombstone fence lost")
+	}
+	w.Current = selectionPolicy("c", "10.244.1.8:8080")
+	w.Current.Revision.UID = "uid2"
+	p, err = planUDPCleanup(context.Background(), []udpPlanWork{w}, 2, udpConditionalDelete, 0, plannerSnapshot([]udpObservedState{selectionState()}, &calls))
+	if err != nil || p.Requests != 0 || !p.Work[0].ScanComplete {
+		t.Fatal("current eligible recreated mapping not preserved")
+	}
+}
+func TestUDPPlannedOutcomesPreservePartialAcknowledgements(t *testing.T) {
+	w := udpPlannedWork{ScanComplete: true, LocalCreator: 2, Batch: udpConditionalBatch{Mode: udpConditionalDelete, States: make([]udpConditionalState, 2)}}
+	for _, tc := range []struct {
+		name     string
+		out      []udpConditionalOutcome
+		err      error
+		deleted  uint64
+		complete bool
+	}{
+		{"deleted-absent", []udpConditionalOutcome{udpConditionalDeleted, udpConditionalAbsent}, nil, 1, true},
+		{"late-error", []udpConditionalOutcome{udpConditionalDeleted, udpConditionalUnknown}, errors.New("ioctl"), 1, false},
+		{"close-error", []udpConditionalOutcome{udpConditionalDeleted, udpConditionalDeleted}, errors.New("close"), 2, false},
+		{"short", []udpConditionalOutcome{udpConditionalDeleted}, nil, 1, false},
+		{"mismatch", []udpConditionalOutcome{udpConditionalDeleted, udpConditionalMismatch}, nil, 1, false},
+		{"stale", []udpConditionalOutcome{udpConditionalDeleted, udpConditionalStale}, nil, 1, false},
+		{"match-not-delete", []udpConditionalOutcome{udpConditionalMatch, udpConditionalMatch}, nil, 0, false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			d, c := finishUDPPlannedWork(w, tc.out, tc.err)
+			if d != tc.deleted || c != tc.complete {
+				t.Fatalf("got%d/%v", d, c)
+			}
+		})
+	}
+	w.Batch.Mode = udpConditionalDryRun
+	if d, c := finishUDPPlannedWork(w, []udpConditionalOutcome{udpConditionalDeleted, udpConditionalAbsent}, nil); d != 0 || c {
+		t.Fatal("dry-run counted deletion/completed")
+	}
+}
+
+func TestUDPCleanupPlanSelectionBoundAndConflictingViews(t *testing.T) {
+	work := make([]udpPlanWork, 64)
+	for i := range work {
+		work[i] = plannerWork("a")
+		work[i].Retired.Revision.Token = "k8s-udp-" + fmt.Sprintf("%032x", i+1)
+	}
+	rows := make([]udpObservedState, 65)
+	for i := range rows {
+		rows[i] = selectionState()
+		rows[i].ID = uint64(i + 1)
+	}
+	calls := 0
+	p, err := planUDPCleanup(context.Background(), work, 2, udpConditionalDelete, 0, plannerSnapshot(rows, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if calls != 1 || p.Requests != 64 || p.Checks > udpPlanCheckLimit+1 {
+		t.Fatalf("unbounded selection %+v", p)
+	}
+	if p.NextRow != 1 {
+		t.Fatal("check budget overwrote request fairness hint")
+	}
+	for _, w := range p.Work {
+		if w.ScanComplete {
+			t.Fatal("budget-limited scan completed")
+		}
+	}
+	work = work[:2]
+	work[1].Current = selectionPolicy("e")
+	calls = 0
+	if _, err = planUDPCleanup(context.Background(), work, 2, udpConditionalDelete, 0, plannerSnapshot(nil, &calls)); err == nil || calls != 0 {
+		t.Fatal("conflicting current generations enumerated")
+	}
+}
+
+func TestUDPCleanupPlanFreshRowRotationAvoidsMismatchStarvation(t *testing.T) {
+	rows := make([]udpObservedState, 65)
+	for i := range rows {
+		rows[i] = selectionState()
+		rows[i].ID = uint64(i + 1)
+	}
+	calls := 0
+	work := []udpPlanWork{plannerWork("a")}
+	first, err := planUDPCleanup(context.Background(), work, 2, udpConditionalDelete, 0, plannerSnapshot(rows, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	outcomes := make([]udpConditionalOutcome, 64)
+	for i := range outcomes {
+		outcomes[i] = udpConditionalMismatch
+	}
+	if _, complete := finishUDPPlannedWork(first.Work[0], outcomes, nil); complete {
+		t.Fatal("mismatches completed")
+	}
+	second, err := planUDPCleanup(context.Background(), work, 2, udpConditionalDelete, first.NextRow, plannerSnapshot(rows, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if calls != 2 || second.Work[0].Batch.States[0].ID != 65 {
+		t.Fatal("tail owned state starved behind persistent foreign matches")
+	}
+	// Hint is just an ordinal in a NEW snapshot; removal/reordering never replays
+	// stored IDs or treats skipped prefix as already qualified.
+	fresh := []udpObservedState{selectionState()}
+	fresh[0].ID = 999
+	third, err := planUDPCleanup(context.Background(), work, 2, udpConditionalDelete, second.NextRow, plannerSnapshot(fresh, &calls))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if third.Work[0].Batch.States[0].ID != 999 || !third.Work[0].ScanComplete {
+		t.Fatal("fresh inventory not fully re-evaluated")
+	}
+}
+
+func TestUDPCleanupPlanRejectsConflictingSourceScopeBeforeInventory(t *testing.T) {
+	work := []udpPlanWork{plannerWork("a"), plannerWork("b")}
+	work[1].Current.LocalPodCIDR = netip.MustParsePrefix("10.244.1.0/25")
+	calls := 0
+	if _, err := planUDPCleanup(context.Background(), work, 2, udpConditionalDelete, 0, plannerSnapshot(nil, &calls)); err == nil || calls != 0 {
+		t.Fatal("same rules with different source scope accepted")
+	}
+	oversized := make([]udpPlanWork, udpPlanWorkLimit+1)
+	p, err := planUDPCleanup(context.Background(), oversized, 2, udpConditionalDelete, 0, plannerSnapshot(nil, &calls))
+	if err == nil || len(p.Work) != 0 || calls != 0 {
+		t.Fatal("oversized work allocated/enumerated")
+	}
+}
