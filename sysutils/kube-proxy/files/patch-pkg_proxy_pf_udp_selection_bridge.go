--- pkg/proxy/pf/udp_selection_bridge.go.orig
+++ pkg/proxy/pf/udp_selection_bridge.go
@@ -0,0 +1,24 @@
+package pf
+
+import "fmt"
+
+// No byte decoding occurs here. Both inventory and bridge expose host-order
+// numeric IDs/creator/ports/rdomain. The native bridge alone encodes ABI fields.
+// Protocol and direction remain explicit until this conversion validates them.
+func udpSelectionBridgeState(s udpObservedState) (udpConditionalState, error) {
+	if s.Protocol != 17 || (s.Direction != 1 && s.Direction != 2) {
+		return udpConditionalState{}, fmt.Errorf("not an exact directional UDP state")
+	}
+	out := udpConditionalState{ID: s.ID, Creator: s.Creator, Interface: s.Interface, Out: s.Direction == 2}
+	for i, key := range []udpObservedKey{s.Wire, s.Stack} {
+		out.Keys[i].RDomain = key.RoutingDomain
+		for j, ep := range key.Address {
+			if !ep.IsValid() {
+				return udpConditionalState{}, fmt.Errorf("invalid state endpoint")
+			}
+			out.Keys[i].Addresses[j] = ep.Addr()
+			out.Keys[i].Ports[j] = ep.Port()
+		}
+	}
+	return out, nil
+}
