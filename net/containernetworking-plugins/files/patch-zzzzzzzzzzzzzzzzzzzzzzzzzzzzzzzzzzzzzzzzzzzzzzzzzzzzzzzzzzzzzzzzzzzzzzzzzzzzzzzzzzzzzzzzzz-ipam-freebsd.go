--- pkg/ipam/ipam_freebsd.go
+++ pkg/ipam/ipam_freebsd.go
@@ -43,6 +43,18 @@
 	return n.IP.To16() != nil && bits == 128
 }
 
+// A nil gateway requests no explicit next hop; IPv4-mapped addresses
+// follow Go's IPv4 family semantics.
+func validGateway(gw, address net.IP) bool {
+	if gw == nil {
+		return true
+	}
+	if gw.To16() == nil {
+		return false
+	}
+	return (gw.To4() != nil) == (address.To4() != nil)
+}
+
 // ConfigureIface takes the result of IPAM plugin and
 // applies to the ifName interface
 func ConfigureIface(contNS gojail.Jail, ifName string, res *current.Result) error {
@@ -62,6 +74,9 @@
 		if !validConfiguredNetwork(ipc.Address) {
 			return fmt.Errorf("invalid address for IP config %d", i)
 		}
+		if !validGateway(ipc.Gateway, ipc.Address.IP) {
+			return fmt.Errorf("invalid gateway for IP config %d", i)
+		}
 		idx := *ipc.Interface
 		if idx < 0 || idx >= len(res.Interfaces) || res.Interfaces[idx] == nil || res.Interfaces[idx].Name != ifName {
 			return fmt.Errorf("invalid interface reference %d for IP config %d", idx, i)
@@ -74,6 +89,9 @@
 		if !validConfiguredNetwork(route.Dst) {
 			return fmt.Errorf("invalid destination for route %d", i)
 		}
+		if !validGateway(route.GW, route.Dst.IP) {
+			return fmt.Errorf("invalid gateway for route %d", i)
+		}
 	}
 
 	var v4gw, v6gw net.IP
