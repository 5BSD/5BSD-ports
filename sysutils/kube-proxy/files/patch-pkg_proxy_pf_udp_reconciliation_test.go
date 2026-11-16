--- pkg/proxy/pf/udp_reconciliation_test.go.orig
+++ pkg/proxy/pf/udp_reconciliation_test.go
@@ -0,0 +1,355 @@
+package pf
+
+import (
+	"context"
+	"errors"
+	"fmt"
+	"net/netip"
+	"strings"
+	"testing"
+	"time"
+
+	v1 "k8s.io/api/core/v1"
+	utilexec "k8s.io/utils/exec"
+)
+
+// Extend the real fake-command transport to exercise context-bound readback.
+func (e *udpPFExec) CommandContext(ctx context.Context, cmd string, args ...string) utilexec.Cmd {
+	return e.Command(cmd, args...)
+}
+
+func cleanupRuntimeFixture(t *testing.T) (*Proxier, *udpPFExec, *time.Time) {
+	t.Helper()
+	t.Setenv("FIVEBSD_PF_JOURNAL_DIR", "")
+	p, e, _ := newUDPTestProxier(t)
+	j, _ := memoryJournal()
+	p.udpOwnership = j
+	c, err := newUDPReconciliation("observe", j, v1.IPv4Protocol, []string{"10.244.1.0/24"})
+	if err != nil {
+		t.Fatal(err)
+	}
+	now := time.Now()
+	c.now = func() time.Time { return now }
+	c.after = func(time.Duration, func()) *time.Timer { return nil }
+	j.cleanupClock = c.now
+	j.cleanupReadyAt = now
+	p.udpCleanup = c
+	return p, e, &now
+}
+func runtimeService() *v1.Service {
+	s := udpTestService()
+	s.Spec.Type = v1.ServiceTypeClusterIP
+	s.Spec.Ports[0].NodePort = 0
+	s.UID = "uid1"
+	return s
+}
+func runtimeState(id uint64) udpObservedState {
+	s := selectionState()
+	s.ID = id
+	s.Wire.Address[1] = netip.MustParseAddrPort("10.96.0.20:53")
+	s.Stack.Address[1] = netip.MustParseAddrPort("10.244.1.9:5353")
+	return s
+}
+func TestUDPReconciliationSerializedLateStateRevalidation(t *testing.T) {
+	p, e, now := cleanupRuntimeFixture(t)
+	svc := runtimeService()
+	slice := udpTestSlice()
+	inventoryCalls, calls := 0, 0
+	stateID := uint64(1)
+	p.udpCleanup.inventory = func(context.Context) (udpPlanInventory, error) {
+		inventoryCalls++
+		if p.mu.TryLock() {
+			p.mu.Unlock()
+			t.Fatal("inventory not serialized with rule reconciliation")
+		}
+		return udpPlanInventory{States: []udpObservedState{runtimeState(stateID)}, LocalCreator: 2, Complete: true}, nil
+	}
+	p.udpCleanup.conditional = func(_ context.Context, b udpConditionalBatch) ([]udpConditionalOutcome, error) {
+		calls++
+		if p.mu.TryLock() {
+			p.mu.Unlock()
+			t.Fatal("conditional call outside sync lock")
+		}
+		if b.Mode != udpConditionalDryRun || len(b.States) != 1 || b.States[0].ID != stateID {
+			t.Fatal("unexpected request")
+		}
+		r := p.udpOwnership.data.Anchors[strings.TrimPrefix(b.Anchor, "cni-rdr/")]
+		if !r.Cleanup[b.RetiredOwner].Inflight {
+			t.Fatal("request before durable begin")
+		}
+		return []udpConditionalOutcome{udpConditionalMatch}, nil
+	}
+	p.OnServiceAdd(svc)
+	p.OnEndpointSliceAdd(slice)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	anchor := strings.TrimPrefix(udpServiceAnchor(p, v1.ProtocolUDP), "cni-rdr/")
+	r := p.udpOwnership.data.Anchors[anchor]
+	old := r.History[r.Active].Token
+	if len(r.Installed) != 1 || inventoryCalls != 0 {
+		t.Fatal("initial installation not atomic/no retirement expected")
+	}
+	*now = now.Add(time.Minute)
+	p.OnEndpointSliceDelete(slice)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	r = p.udpOwnership.data.Anchors[anchor]
+	active := r.History[r.Active].Token
+	if calls != 1 || inventoryCalls != 1 || r.Cleanup[old].Scanned || r.Cleanup[old].Deleted != 0 {
+		t.Fatal("dryrun became cleanup completion")
+	}
+	// Model a pre-integration historical observation; later same-generation state
+	// must trigger fresh enumeration, without a synthetic generation rotation.
+	w := r.Cleanup[old]
+	w.Scanned = true
+	r.Cleanup[old] = w
+	stateID = 2
+	*now = now.Add(time.Minute)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	r = p.udpOwnership.data.Anchors[anchor]
+	if calls != 2 || inventoryCalls != 2 || r.History[r.Active].Token != active || r.Cleanup[old].Scanned {
+		t.Fatal("late state suppressed or fake generation installed")
+	}
+	for _, cmd := range e.calls {
+		if strings.Contains(cmd, "-k ") || strings.Contains(cmd, "-F states") {
+			t.Fatal("broad state mutation")
+		}
+	}
+}
+func TestUDPReconciliationUnsupportedPolicyPreservesRulesAndPending(t *testing.T) {
+	p, e, now := cleanupRuntimeFixture(t)
+	svc := runtimeService()
+	slice := udpTestSlice()
+	p.udpCleanup.inventory = func(context.Context) (udpPlanInventory, error) {
+		t.Fatal("unsupported policy inventoried")
+		return udpPlanInventory{}, nil
+	}
+	p.OnServiceAdd(svc)
+	p.OnEndpointSliceAdd(slice)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	replacement := svc.DeepCopy()
+	replacement.Spec.Type = v1.ServiceTypeNodePort
+	replacement.Spec.Ports[0].NodePort = 30053
+	*now = now.Add(time.Minute)
+	p.OnServiceUpdate(svc, replacement)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	anchor := udpServiceAnchor(p, v1.ProtocolUDP)
+	key := strings.TrimPrefix(anchor, "cni-rdr/")
+	if !strings.Contains(e.rules[anchor], "30053") || p.udpCleanup.unavailable[key] == "" || !strings.Contains(p.udpCleanup.status[key], "unsupported") {
+		t.Fatal("unsupported mode broke normal policy or hid status")
+	}
+}
+func TestUDPReconciliationCommitFailurePreventsNewCleanup(t *testing.T) {
+	p, e, now := cleanupRuntimeFixture(t)
+	svc := runtimeService()
+	slice := udpTestSlice()
+	p.udpCleanup.inventory = func(context.Context) (udpPlanInventory, error) {
+		t.Fatal("failed commit inventoried")
+		return udpPlanInventory{}, nil
+	}
+	p.OnServiceAdd(svc)
+	p.OnEndpointSliceAdd(slice)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	anchor := udpServiceAnchor(p, v1.ProtocolUDP)
+	before := e.rules[anchor]
+	p.udpOwnership.persist = func([]byte) error { return errors.New("durability failure") }
+	*now = now.Add(time.Minute)
+	p.OnEndpointSliceDelete(slice)
+	if p.syncProxyRules() == nil || !p.udpOwnership.blocked || e.rules[anchor] != before {
+		t.Fatal("failed intent allowed mutation")
+	}
+}
+func TestUDPReconciliationConfigurationAndSnapshotCreator(t *testing.T) {
+	j, _ := memoryJournal()
+	for _, tc := range []struct {
+		setting string
+		journal *udpJournal
+		family  v1.IPFamily
+		cidrs   []string
+	}{
+		{"delete", j, v1.IPv4Protocol, []string{"10.244.1.0/24"}},
+		{"observe", j, v1.IPv4Protocol, []string{"10.244.1.0/24", "fd00::/64"}},
+		{"observe", j, v1.IPv4Protocol, []string{"fd00::/64", "10.244.1.0/24"}},
+		{"bad", j, v1.IPv4Protocol, nil}, {"observe", nil, v1.IPv4Protocol, []string{"10.244.1.0/24"}},
+		{"observe", j, v1.IPv6Protocol, []string{"fd00::/64"}}, {"observe", j, v1.IPv4Protocol, nil},
+	} {
+		if _, err := newUDPReconciliation(tc.setting, tc.journal, tc.family, tc.cidrs); err == nil {
+			t.Fatal("invalid configuration accepted")
+		}
+	}
+	if c, err := newUDPReconciliation("", nil, v1.IPv6Protocol, nil); err != nil || c != nil {
+		t.Fatal("opt-out behavior changed")
+	}
+	for _, creator := range []uint32{0, 3} {
+		calls := 0
+		p, err := planUDPCleanup(context.Background(), []udpPlanWork{plannerWork("a")}, 2, udpConditionalDelete, 0, func(context.Context) (udpPlanInventory, error) {
+			calls++
+			return udpPlanInventory{States: []udpObservedState{selectionState()}, Complete: true, LocalCreator: creator}, nil
+		})
+		if err == nil || calls != 1 || p.Requests != 0 {
+			t.Fatal("mismatched/zero snapshot creator accepted")
+		}
+	}
+}
+
+func TestUDPReconciliationInventoryFailureBackoffAndInflightRecovery(t *testing.T) {
+	p, e, now := cleanupRuntimeFixture(t)
+	svc := runtimeService()
+	slice := udpTestSlice()
+	calls := 0
+	p.udpCleanup.inventory = func(context.Context) (udpPlanInventory, error) {
+		calls++
+		if calls == 1 {
+			return udpPlanInventory{}, errors.New("inventory incomplete")
+		}
+		return udpPlanInventory{LocalCreator: 2, Complete: true}, nil
+	}
+	p.OnServiceAdd(svc)
+	p.OnEndpointSliceAdd(slice)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	anchor := strings.TrimPrefix(udpServiceAnchor(p, v1.ProtocolUDP), "cni-rdr/")
+	r := p.udpOwnership.data.Anchors[anchor]
+	old := r.History[r.Active].Token
+	*now = now.Add(time.Minute)
+	p.OnEndpointSliceDelete(slice)
+	if p.syncProxyRules() == nil {
+		t.Fatal("inventory failure hidden")
+	}
+	if p.syncProxyRules() != nil || calls != 1 {
+		t.Fatal("rapid sync bypassed bounded cycle delay")
+	}
+	// Abandoned prior process attempt must reach begin recovery, not an observation
+	// reopen error forever. Retain the actual attempt identity/counters.
+	r = p.udpOwnership.data.Anchors[anchor]
+	w := r.Cleanup[old]
+	w.Inflight = true
+	r.Cleanup[old] = w
+	*now = now.Add(time.Minute)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	w = p.udpOwnership.data.Anchors[anchor].Cleanup[old]
+	if calls != 2 || w.Inflight || w.Uncertain != 1 || w.Scanned {
+		t.Fatalf("restart attempt not conservatively recovered %+v", w)
+	}
+	if !strings.Contains(e.rules["cni-rdr/"+anchor], "block drop") {
+		t.Fatal("cleanup failure changed Service policy")
+	}
+}
+
+func TestUDPReconciliationRotatesAnchorWorkWithoutRepeatingInventory(t *testing.T) {
+	p, e, now := cleanupRuntimeFixture(t)
+	j := p.udpOwnership
+	j.data.Version = 2
+	for i := 0; i < 65; i++ {
+		old, current := selectionPolicy("a", "10.244.1.8:8080"), selectionPolicy("b")
+		anchor := fmt.Sprintf("kube-svc-%03d", i)
+		old.Anchor = anchor
+		current.Anchor = anchor
+		old.Revision.Token = "k8s-udp-" + fmt.Sprintf("%032x", 2*i+1)
+		current.Revision.Token = "k8s-udp-" + fmt.Sprintf("%032x", 2*i+2)
+		old.Fingerprint = ruleFingerprint(labeledUDPRules(old.Revision))
+		current.Fingerprint = ruleFingerprint(labeledUDPRules(current.Revision))
+		j.data.Anchors[anchor] = &udpAnchorRecord{History: []udpRevision{old.Revision, current.Revision}, Active: 1, Pending: -1, Fingerprint: current.Fingerprint, Installed: map[string]udpInstalledPolicy{old.Revision.Token: old, current.Revision.Token: current}, Cleanup: map[string]udpCleanupWork{old.Revision.Token: {Against: current.Revision.Token}}}
+		e.rules["cni-rdr/"+anchor] = labeledUDPRules(current.Revision)
+	}
+	writes := 0
+	j.persist = func([]byte) error { writes++; return nil }
+	inventories := 0
+	p.udpCleanup.inventory = func(context.Context) (udpPlanInventory, error) {
+		inventories++
+		return udpPlanInventory{Complete: true, LocalCreator: 2}, nil
+	}
+	// Direct invocation models the already-held sync lock and does not delete the
+	// synthetic retired Services through the separate full Service map path.
+	p.mu.Lock()
+	err := p.reconcileUDPCleanup(context.Background())
+	p.mu.Unlock()
+	if err != nil {
+		t.Fatal(err)
+	}
+	attempted := 0
+	for _, r := range j.data.Anchors {
+		for _, w := range r.Cleanup {
+			if w.Attempts > 0 {
+				attempted++
+			}
+		}
+	}
+	if attempted != 64 || inventories != 1 || writes != 2 {
+		t.Fatal("work/inventory bound violated")
+	}
+	*now = now.Add(time.Minute)
+	p.mu.Lock()
+	err = p.reconcileUDPCleanup(context.Background())
+	p.mu.Unlock()
+	if err != nil {
+		t.Fatal(err)
+	}
+	attempted = 0
+	for _, r := range j.data.Anchors {
+		for _, w := range r.Cleanup {
+			if w.Attempts > 0 {
+				attempted++
+			}
+			if w.Scanned {
+				t.Fatal("empty inventory claimed invalidation")
+			}
+		}
+	}
+	if attempted != 65 || inventories != 2 || writes != 4 {
+		t.Fatal("last anchor starved or repeated full inventory")
+	}
+}
+
+func TestUDPReconciliationFinishesAcceptedBatchDespiteJoinedErrors(t *testing.T) {
+	p, e, _ := cleanupRuntimeFixture(t)
+	j, _, observed, _ := cleanupBatchFixture(t, 2, 2)
+	p.udpOwnership = j
+	p.udpCleanup.now = j.cleanupClock
+	for anchor, rules := range observed {
+		e.rules["cni-rdr/"+anchor] = rules
+	}
+	e.fail = "-a cni-rdr/kube-svc-batch-0 -sr"
+	writes, inventories, calls := 0, 0, 0
+	j.persist = func([]byte) error { writes++; return nil }
+	p.udpCleanup.inventory = func(context.Context) (udpPlanInventory, error) {
+		inventories++
+		return udpPlanInventory{States: []udpObservedState{selectionState()}, LocalCreator: 2, Complete: true}, nil
+	}
+	p.udpCleanup.conditional = func(context.Context, udpConditionalBatch) ([]udpConditionalOutcome, error) {
+		calls++
+		return []udpConditionalOutcome{udpConditionalMatch}, errors.New("late END failure")
+	}
+	p.mu.Lock()
+	err := p.reconcileUDPCleanup(context.Background())
+	p.mu.Unlock()
+	if err == nil || inventories != 1 || calls != 1 || writes != 2 {
+		t.Fatalf("accepted batch abandoned: err%v inventory%d calls%d writes%d", err, inventories, calls, writes)
+	}
+	for anchor, r := range j.data.Anchors {
+		for _, w := range r.Cleanup {
+			if w.Inflight || w.Scanned || w.Deleted != 0 {
+				t.Fatalf("wrong completion %+v", w)
+			}
+			if strings.HasSuffix(anchor, "-0") && w.Attempts != 0 {
+				t.Fatal("failed read authorized intent")
+			}
+			if strings.HasSuffix(anchor, "-1") && w.Attempts != 1 {
+				t.Fatal("independent eligible attempt skipped")
+			}
+		}
+	}
+}
