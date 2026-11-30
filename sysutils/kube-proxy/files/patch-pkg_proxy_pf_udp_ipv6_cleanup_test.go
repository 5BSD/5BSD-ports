--- pkg/proxy/pf/udp_ipv6_cleanup_test.go.orig
+++ pkg/proxy/pf/udp_ipv6_cleanup_test.go
@@ -0,0 +1,153 @@
+package pf
+
+import (
+	"context"
+	"net"
+	"net/netip"
+	"testing"
+	"time"
+
+	v1 "k8s.io/api/core/v1"
+	discovery "k8s.io/api/discovery/v1"
+)
+
+type ipv6UDPNetwork struct{}
+
+func (*ipv6UDPNetwork) InterfaceAddrs() ([]net.Addr, error) {
+	return []net.Addr{&net.IPNet{IP: net.ParseIP("fd00:100::1"), Mask: net.CIDRMask(64, 128)}, &net.IPNet{IP: net.ParseIP("::1"), Mask: net.CIDRMask(128, 128)}, &net.IPNet{IP: net.ParseIP("fe80::1"), Mask: net.CIDRMask(64, 128)}}, nil
+}
+
+// Reconcile through real service and endpoint change trackers and fake PF I/O.
+// This does not exercise PF's kernel state representation or packet forwarding.
+func TestUDPIPv6ServiceCleanupReconcile(t *testing.T) {
+	exec := &udpPFExec{rules: map[string]string{}}
+	p, err := NewProxier(context.Background(), v1.IPv6Protocol, exec, time.Second, time.Millisecond,
+		NewDetectLocalByCIDR("fd00:244::/64"), "worker", net.ParseIP("fd00:100::1"), nil, nil, nil)
+	if err != nil {
+		t.Fatal(err)
+	}
+	p.networkInterfacer = &ipv6UDPNetwork{}
+	p.setInitialized(true)
+	svc := udpTestService()
+	svc.Spec.ClusterIP = "fd00:96::20"
+	svc.Spec.ClusterIPs = []string{svc.Spec.ClusterIP}
+	svc.Spec.IPFamilies = []v1.IPFamily{v1.IPv6Protocol}
+	ep := udpTestSlice()
+	ep.AddressType = discovery.AddressTypeIPv6
+	ep.Endpoints[0].Addresses = []string{"fd00:244::9"}
+	p.OnServiceAdd(svc)
+	p.OnEndpointSliceAdd(ep)
+	ap := netip.MustParseAddrPort
+	s := udpObservedState{ID: 1, Creator: 42, Protocol: 17, Direction: 1, Interface: "epair0a"}
+	s.Wire.Address = [2]netip.AddrPort{ap("[fd00:244::4]:41000"), ap("[fd00:96::20]:53")}
+	s.Stack.Address = [2]netip.AddrPort{ap("[fd00:244::4]:41000"), ap("[fd00:244::8]:5353")}
+	snapshot := udpPlanInventory{States: []udpObservedState{s}, Complete: true, LocalCreator: 42}
+	var killed []udpExistingStateID
+	p.udpInventory = func(context.Context) (udpPlanInventory, error) { return snapshot, nil }
+	p.udpRemove = func(_ context.Context, ids []udpExistingStateID) (int, error) {
+		killed = append(killed, ids...)
+		return len(ids), nil
+	}
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	_, unsupported, err := udpServingClusterIPs(p.svcPortMap, p.endpointsMap, []net.IP{net.ParseIP("fd00:100::1"), net.ParseIP("fe80::1"), net.ParseIP("::1")})
+	if err != nil || unsupported != 1 {
+		t.Fatalf("scoped frontend must be reported: count %d error %v", unsupported, err)
+	}
+	if len(killed) != 1 || killed[0].ID != 1 {
+		t.Fatalf("stale cluster IP: %v", killed)
+	}
+	// A selected node address is a NodePort frontend. A serving endpoint is kept.
+	snapshot.States[0].Wire.Address[1] = ap("[fd00:100::1]:30053")
+	snapshot.States[0].Stack.Address[1] = ap("[fd00:244::9]:5353")
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if len(killed) != 1 {
+		t.Fatalf("serving endpoint deleted: %v", killed)
+	}
+	snapshot.States[0].Stack.Address[1] = ap("[fd00:244::8]:5353")
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if len(killed) != 2 {
+		t.Fatalf("stale NodePort mapping retained: %v", killed)
+	}
+	snapshot.States[0].Wire.Address[1] = ap("[fd00:100::99]:30053")
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if len(killed) != 2 {
+		t.Fatalf("unselected NodePort address deleted: %v", killed)
+	}
+	snapshot.States[0].Wire.Address[1] = ap("[::1]:30053")
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if len(killed) != 2 {
+		t.Fatalf("loopback NodePort address is not redirected: %v", killed)
+	}
+	snapshot.States[0].Wire.Address[1] = ap("[fe80::1]:30053")
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if len(killed) != 2 {
+		t.Fatalf("scoped NodePort address was selected without scope: %v", killed)
+	}
+}
+
+func TestUDPIPv6OutboundAndCrossFamilyPreservation(t *testing.T) {
+	ap := netip.MustParseAddrPort
+	frontend, old := ap("[fd00:96::20]:53"), ap("[fd00:244::8]:5353")
+	serving := map[netip.AddrPort]map[netip.AddrPort]bool{frontend: {ap("[fd00:244::9]:5353"): true}}
+	s := udpObservedState{ID: 1, Creator: 42, Protocol: 17, Direction: 2}
+	s.Stack.Address = [2]netip.AddrPort{frontend, ap("[fd00:100::1]:41000")}
+	s.Wire.Address = [2]netip.AddrPort{old, ap("[fd00:100::1]:50000")}
+	x := s
+	x.ID = 2
+	x.Wire.Address[0] = ap("10.244.1.8:5353")
+	tcp := s
+	tcp.ID = 3
+	tcp.Protocol = 6
+	imported := s
+	imported.ID = 4
+	imported.Creator = 43
+	scoped := s
+	scoped.ID = 5
+	scoped.Wire.Address[0] = ap("[fe80::8]:5353")
+	snapshot := udpPlanInventory{States: []udpObservedState{s, x, tcp, imported, scoped}, Complete: true, LocalCreator: 42}
+	r, err := cleanupUDPClusterIPs(context.Background(), serving, func(context.Context) (udpPlanInventory, error) { return snapshot, nil }, func(_ context.Context, ids []udpExistingStateID) (int, error) {
+		if len(ids) != 1 || ids[0].ID != 1 {
+			t.Fatalf("wrong IDs: %v", ids)
+		}
+		return 1, nil
+	})
+	if err != nil || r.Deleted != 1 || r.Unsupported != 3 {
+		t.Fatalf("%+v %v", r, err)
+	}
+}
+
+// NodePort rules omit loopback even when nodePortAddresses selected it. net.ParseIP
+// returns a 16-byte IPv4-mapped value, so normalization must precede the check.
+func TestUDPIPv4MappedLoopbackNotFrontend(t *testing.T) {
+	p, _, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	p.OnEndpointSliceAdd(udpTestSlice())
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	frontends, unsupported, err := udpServingClusterIPs(p.svcPortMap, p.endpointsMap, []net.IP{net.ParseIP("127.0.0.1"), net.ParseIP("172.30.55.2")})
+	if err != nil {
+		t.Fatal(err)
+	}
+	if unsupported != 0 {
+		t.Fatalf("IPv4 loopback is not a redirected frontend: %d", unsupported)
+	}
+	if _, ok := frontends[netip.MustParseAddrPort("127.0.0.1:30053")]; ok {
+		t.Fatal("mapped loopback selected")
+	}
+	if _, ok := frontends[netip.MustParseAddrPort("172.30.55.2:30053")]; !ok {
+		t.Fatal("selected node IP omitted")
+	}
+}
