--- pkg/proxy/pf/udp_inventory_types.go.orig
+++ pkg/proxy/pf/udp_inventory_types.go
@@ -0,0 +1,20 @@
+package pf
+
+import "net/netip"
+
+type udpObservedKey struct {
+	Address       [2]netip.AddrPort
+	RoutingDomain uint16
+}
+type udpObservedState struct {
+	ID                  uint64
+	Creator             uint32
+	Protocol, Direction uint8
+	Interface           string
+	Wire, Stack         udpObservedKey
+}
+type udpPlanInventory struct {
+	States       []udpObservedState
+	LocalCreator uint32
+	Complete     bool
+}
