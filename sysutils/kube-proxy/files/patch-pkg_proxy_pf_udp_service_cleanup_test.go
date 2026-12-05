--- pkg/proxy/pf/udp_service_cleanup_test.go.orig
+++ pkg/proxy/pf/udp_service_cleanup_test.go
@@ -0,0 +1,280 @@
+package pf
+
+import (
+	"context"
+	"errors"
+	"net/netip"
+	"strings"
+	"testing"
+)
+
+func existingFixture() (map[netip.AddrPort]map[netip.AddrPort]bool, udpPlanInventory) {
+	ap := netip.MustParseAddrPort
+	frontend := ap("10.96.0.1:5353")
+	backend := ap("10.244.1.2:5353")
+	client := ap("10.244.1.4:41000")
+	s := udpObservedState{ID: 1, Creator: 42, Protocol: 17, Direction: 1, Interface: "epair0b"}
+	s.Wire.Address = [2]netip.AddrPort{client, frontend}
+	s.Stack.Address = [2]netip.AddrPort{client, backend}
+	return map[netip.AddrPort]map[netip.AddrPort]bool{frontend: {ap("10.244.1.3:5353"): true}}, udpPlanInventory{States: []udpObservedState{s}, LocalCreator: 42, Complete: true}
+}
+
+func TestUDPStateDeletionFailsClosedWithoutConditionalBridge(t *testing.T) {
+	deleted, err := removeUDPExistingStates(context.Background(), []udpExistingStateID{{ID: 1, Creator: 42}})
+	if deleted != 0 || err == nil || !strings.Contains(err.Error(), "DIOCUDPSTATECOND bridge is not integrated") {
+		t.Fatalf("legacy state deletion was not blocked: deleted=%d err=%v", deleted, err)
+	}
+}
+func TestExistingUDPSelectsOnlyRemovedBackend(t *testing.T) {
+	serving, snapshot := existingFixture()
+	old := snapshot.States[0]
+	for i := 0; i < 6; i++ {
+		s := old
+		s.ID = uint64(i + 2)
+		switch i {
+		case 0:
+			s.Protocol = 6
+		case 1:
+			s.Wire.Address[1] = s.Stack.Address[1] // direct Pod
+		case 2:
+			s.Stack.Address[1] = netip.MustParseAddrPort("10.244.1.3:5353")
+		case 3:
+			s.Creator++ // imported/nonlocal preserved
+		case 4:
+			s.Stack.Address[0] = netip.MustParseAddrPort("10.0.0.1:1000") // source NAT still identifies original frontend
+		case 5:
+			s.Direction = 2
+		}
+		snapshot.States = append(snapshot.States, s)
+	}
+	calls := 0
+	r, err := cleanupUDPClusterIPs(context.Background(), serving, func(context.Context) (udpPlanInventory, error) { calls++; return snapshot, nil }, func(_ context.Context, ids []udpExistingStateID) (int, error) {
+		if len(ids) != 2 || ids[0] != (udpExistingStateID{1, 42}) || ids[1] != (udpExistingStateID{6, 42}) {
+			t.Fatalf("wrong selection %+v", ids)
+		}
+		return 1, nil
+	})
+	if err != nil || calls != 1 || r.Deleted != 1 || r.Unsupported != 1 {
+		t.Fatalf("%+v %v calls%d", r, err, calls)
+	}
+}
+func TestExistingUDPEmptyDeleteThenRecreated(t *testing.T) {
+	serving, snapshot := existingFixture()
+	scans := 0
+	kills := 0
+	scan := func(context.Context) (udpPlanInventory, error) { scans++; return snapshot, nil }
+	kill := func(_ context.Context, ids []udpExistingStateID) (int, error) {
+		kills += len(ids)
+		return len(ids), nil
+	}
+	// Matches upstream empty/deleted behavior: no cleanup, but no obsolete IDs saved.
+	for i := 0; i < 2; i++ {
+		if _, e := cleanupUDPClusterIPs(context.Background(), nil, scan, kill); e != nil {
+			t.Fatal(e)
+		}
+	}
+	if scans != 0 || kills != 0 {
+		t.Fatal("empty/deleted scanned")
+	}
+	if _, e := cleanupUDPClusterIPs(context.Background(), serving, scan, kill); e != nil || kills != 1 {
+		t.Fatalf("recreated frontend failed %v", e)
+	}
+	// Endpoint reappearance retains flow on a fresh scan.
+	for _, set := range serving {
+		set[snapshot.States[0].Stack.Address[1]] = true
+	}
+	if _, e := cleanupUDPClusterIPs(context.Background(), serving, scan, kill); e != nil || kills != 1 {
+		t.Fatalf("eligible endpoint removed %v", e)
+	}
+}
+func TestExistingUDPFailuresPreserveAcknowledgedCount(t *testing.T) {
+	serving, snapshot := existingFixture()
+	failure := errors.New("ioctl failure")
+	r, e := cleanupUDPClusterIPs(context.Background(), serving, func(context.Context) (udpPlanInventory, error) { return snapshot, nil }, func(context.Context, []udpExistingStateID) (int, error) { return 0, failure })
+	if !errors.Is(e, failure) || r.Selected != 1 || r.Deleted != 0 {
+		t.Fatalf("%+v %v", r, e)
+	}
+	snapshot.Complete = false
+	_, e = cleanupUDPClusterIPs(context.Background(), serving, func(context.Context) (udpPlanInventory, error) { return snapshot, nil }, func(context.Context, []udpExistingStateID) (int, error) {
+		t.Fatal("incomplete inventory deleted")
+		return 0, nil
+	})
+	if e == nil {
+		t.Fatal("incomplete accepted")
+	}
+}
+func TestExistingUDPExpiredContextNoInventory(t *testing.T) {
+	serving, _ := existingFixture()
+	ctx, cancel := context.WithCancel(context.Background())
+	cancel()
+	_, e := cleanupUDPClusterIPs(ctx, serving, func(context.Context) (udpPlanInventory, error) {
+		t.Fatal("scan after cancellation")
+		return udpPlanInventory{}, nil
+	}, func(context.Context, []udpExistingStateID) (int, error) {
+		t.Fatal("delete after cancellation")
+		return 0, nil
+	})
+	if !errors.Is(e, context.Canceled) {
+		t.Fatal(e)
+	}
+}
+
+func TestExistingUDPReconcileNodePortAndFailureRetry(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	p.OnEndpointSliceAdd(udpTestSlice())
+	_, snapshot := existingFixture()
+	snapshot.States[0].Wire.Address[1] = netip.MustParseAddrPort("172.30.55.2:30053")
+	snapshot.States[0].Stack.Address[1] = netip.MustParseAddrPort("10.244.1.8:5353")
+	scans, kills := 0, 0
+	p.udpInventory = func(context.Context) (udpPlanInventory, error) { scans++; return snapshot, nil }
+	p.udpRemove = func(_ context.Context, ids []udpExistingStateID) (int, error) {
+		kills += len(ids)
+		return len(ids), nil
+	}
+	e.fail = "-f -"
+	if err := p.syncProxyRules(); err == nil {
+		t.Fatal("PF load failure hidden")
+	}
+	if scans != 0 || kills != 0 {
+		t.Fatal("cleanup ran before committed rules")
+	}
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if scans != 1 || kills != 1 {
+		t.Fatalf("NodePort cleanup calls %d/%d", scans, kills)
+	}
+	// Same port on an address outside selected nodeIPs is not our frontend.
+	snapshot.States[0].Wire.Address[1] = netip.MustParseAddrPort("172.30.55.99:30053")
+	changed := udpTestSlice()
+	changed.Endpoints[0].Addresses = []string{"10.244.1.10"}
+	p.OnEndpointSliceUpdate(udpTestSlice(), changed)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if kills != 1 || scans != 2 {
+		t.Fatal("unowned address selected or changed serving view not scanned")
+	}
+}
+
+func TestExistingUDPOutboundAndSourceNAT(t *testing.T) {
+	serving, snapshot := existingFixture()
+	s := snapshot.States[0]
+	frontend := s.Wire.Address[1]
+	backend := s.Stack.Address[1]
+	s.Direction = 2
+	s.Stack.Address = [2]netip.AddrPort{frontend, netip.MustParseAddrPort("172.30.55.2:41000")}
+	s.Wire.Address = [2]netip.AddrPort{backend, netip.MustParseAddrPort("10.244.1.1:50000")}
+	snapshot.States = []udpObservedState{s}
+	r, e := cleanupUDPClusterIPs(context.Background(), serving, func(context.Context) (udpPlanInventory, error) { return snapshot, nil }, func(_ context.Context, ids []udpExistingStateID) (int, error) {
+		if len(ids) != 1 || ids[0].ID != s.ID {
+			t.Fatal(ids)
+		}
+		return 1, nil
+	})
+	if e != nil || r.Deleted != 1 {
+		t.Fatalf("%+v %v", r, e)
+	}
+}
+
+func TestExistingUDPServingUnreadyEndpointPreserved(t *testing.T) {
+	p, _, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	ep := udpTestSlice()
+	no, yes := false, true
+	ep.Endpoints[0].Conditions.Ready = &no
+	ep.Endpoints[0].Conditions.Serving = &yes
+	ep.Endpoints[0].Conditions.Terminating = &yes
+	p.OnEndpointSliceAdd(ep)
+	_, snapshot := existingFixture()
+	snapshot.States[0].Wire.Address[1] = netip.MustParseAddrPort("10.96.0.20:53")
+	snapshot.States[0].Stack.Address[1] = netip.MustParseAddrPort("10.244.1.9:5353")
+	calls := 0
+	p.udpInventory = func(context.Context) (udpPlanInventory, error) { calls++; return snapshot, nil }
+	p.udpRemove = func(context.Context, []udpExistingStateID) (int, error) {
+		t.Fatal("serving unready/terminating endpoint invalidated")
+		return 0, nil
+	}
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if calls != 1 {
+		t.Fatal("current serving map not examined")
+	}
+}
+
+func TestExistingUDPPeriodicScanAndFailureRetries(t *testing.T) {
+	p, _, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	p.OnEndpointSliceAdd(udpTestSlice())
+	scans := 0
+	p.udpInventory = func(context.Context) (udpPlanInventory, error) {
+		scans++
+		if scans == 1 {
+			return udpPlanInventory{}, errors.New("inventory failure")
+		}
+		return udpPlanInventory{Complete: true, LocalCreator: 42}, nil
+	}
+	if p.syncProxyRules() == nil {
+		t.Fatal("inventory error lost")
+	}
+	if e := p.syncProxyRules(); e != nil {
+		t.Fatal(e)
+	}
+	for i := 0; i < 3; i++ {
+		if e := p.syncProxyRules(); e != nil {
+			t.Fatal(e)
+		}
+	}
+	if scans != 5 {
+		t.Fatalf("unchanged syncs must reconcile: %d", scans)
+	}
+	changed := udpTestSlice()
+	changed.Endpoints[0].Addresses = []string{"10.244.1.11"}
+	p.OnEndpointSliceUpdate(udpTestSlice(), changed)
+	if e := p.syncProxyRules(); e != nil {
+		t.Fatal(e)
+	}
+	if scans != 6 {
+		t.Fatal("changed endpoint not rescanned")
+	}
+}
+
+// Delayed visibility simulation, not a kernel race reproducer.
+func TestExistingUDPLateStateAfterFirstScan(t *testing.T) {
+	p, _, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	p.OnEndpointSliceAdd(udpTestSlice())
+	_, snapshot := existingFixture()
+	snapshot.States[0].Wire.Address[1] = netip.MustParseAddrPort("10.96.0.20:53")
+	snapshot.States[0].Stack.Address[1] = netip.MustParseAddrPort("10.244.1.88:5353")
+	scans, killed := 0, 0
+	p.udpInventory = func(context.Context) (udpPlanInventory, error) {
+		scans++
+		if scans == 1 {
+			return udpPlanInventory{Complete: true, LocalCreator: 42}, nil
+		}
+		return snapshot, nil
+	}
+	p.udpRemove = func(_ context.Context, ids []udpExistingStateID) (int, error) {
+		if len(ids) != 1 || ids[0].ID != snapshot.States[0].ID {
+			t.Fatalf("unexpected IDs: %v", ids)
+		}
+		killed += len(ids)
+		return len(ids), nil
+	}
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if killed != 0 {
+		t.Fatal("first empty scan deleted a state")
+	}
+	// No API event: periodic reconciliation must catch the now-visible backend.
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if scans != 2 || killed != 1 {
+		t.Fatalf("late state stranded: scans=%d deleted=%d", scans, killed)
+	}
+}
