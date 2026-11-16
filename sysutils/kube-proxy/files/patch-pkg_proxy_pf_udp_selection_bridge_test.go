--- pkg/proxy/pf/udp_selection_bridge_test.go.orig
+++ pkg/proxy/pf/udp_selection_bridge_test.go
@@ -0,0 +1,70 @@
+package pf
+
+import (
+	"encoding/binary"
+	"net/netip"
+	"testing"
+)
+
+func TestUDPSelectionBridgeLosslessHostOrder(t *testing.T) {
+	s := selectionState()
+	s.ID = 0x0102030405060708
+	s.Creator = 0x090a0b0c
+	s.Wire.RoutingDomain = 0x1234
+	s.Stack.RoutingDomain = 0x5678
+	s.Wire.Address[0] = netip.MustParseAddrPort("10.244.1.4:4660")
+	s.Stack.Address[0] = netip.MustParseAddrPort("10.244.1.5:22136")
+	for _, direction := range []uint8{1, 2} {
+		s.Direction = direction
+		got, err := udpSelectionBridgeState(s)
+		if err != nil {
+			t.Fatal(err)
+		}
+		if got.ID != s.ID || got.Creator != s.Creator || got.Interface != s.Interface || got.Out != (direction == 2) {
+			t.Fatal("identity/direction lost")
+		}
+		for i, key := range []udpObservedKey{s.Wire, s.Stack} {
+			if got.Keys[i].RDomain != key.RoutingDomain {
+				t.Fatal("routing domain changed")
+			}
+			for j, ep := range key.Address {
+				if got.Keys[i].Addresses[j] != ep.Addr() || got.Keys[i].Ports[j] != ep.Port() {
+					t.Fatal("key ordering changed")
+				}
+			}
+		}
+		// The adapter preserves distinct domains, but the bridge correctly rejects
+		// cross-domain translation. Encode a same-domain state for byte checks.
+		got.Keys[1].RDomain = got.Keys[0].RDomain
+		// Round through the REAL encoder: numeric IDs/creator/ports become network
+		// bytes exactly once; routing domain remains a host-order C ABI scalar.
+		b := udpConditionalBatch{Anchor: "cni-rdr/kube-svc-test", RetiredOwner: selectionPolicy("a").Revision.Token, Generation: selectionPolicy("b").Revision.Token, Mode: udpConditionalDryRun, States: []udpConditionalState{got}}
+		encoded, err := encodeUDPConditional(b)
+		if err != nil {
+			t.Fatal(err)
+		}
+		e := encoded[0]
+		if binary.BigEndian.Uint64(e.ID[:]) != s.ID || binary.BigEndian.Uint32(e.Creator[:]) != s.Creator {
+			t.Fatal("ID/creator encoding changed")
+		}
+		for i, key := range []udpObservedKey{s.Wire, s.Stack} {
+			if e.Keys[i].RDomain != s.Wire.RoutingDomain {
+				t.Fatal("rdomain swapped")
+			}
+			for j, ep := range key.Address {
+				if e.Keys[i].Addresses[j] != ep.Addr().As4() || binary.BigEndian.Uint16(e.Keys[i].Ports[j][:]) != ep.Port() {
+					t.Fatal("wire/stack endpoint encoding changed")
+				}
+			}
+		}
+	}
+}
+func TestUDPSelectionBridgeRejectsProtocolAndDirection(t *testing.T) {
+	for _, change := range []func(*udpObservedState){func(s *udpObservedState) { s.Protocol = 6 }, func(s *udpObservedState) { s.Direction = 0 }, func(s *udpObservedState) { s.Direction = 3 }, func(s *udpObservedState) { s.Stack.Address[1] = netip.AddrPort{} }} {
+		s := selectionState()
+		change(&s)
+		if _, err := udpSelectionBridgeState(s); err == nil {
+			t.Fatal("ambiguous state accepted")
+		}
+	}
+}
