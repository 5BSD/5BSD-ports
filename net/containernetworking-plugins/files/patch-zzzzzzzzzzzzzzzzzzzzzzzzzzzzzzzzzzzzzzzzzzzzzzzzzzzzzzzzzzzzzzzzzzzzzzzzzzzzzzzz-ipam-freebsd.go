--- pkg/ipam/ipam_freebsd.go
+++ pkg/ipam/ipam_freebsd.go
@@ -24,6 +24,23 @@
 	"github.com/gizahNL/gojail"
 )
 
+// validConfiguredNetwork requires an address and contiguous mask of the same
+// family. net.IPNet zero values can result from omitted JSON fields.
+func validConfiguredNetwork(n net.IPNet) bool {
+	mask := n.Mask
+	if n.IP.To4() != nil {
+		// net.IPNet.String and Contains use only the final four mask bytes
+		// when a mapped IPv4 address carries a 16-byte mask.
+		if len(mask) == net.IPv6len {
+			mask = mask[12:]
+		}
+		_, bits := mask.Size()
+		return bits == 32
+	}
+	_, bits := mask.Size()
+	return n.IP.To16() != nil && bits == 128
+}
+
 // ConfigureIface takes the result of IPAM plugin and
 // applies to the ifName interface
 func ConfigureIface(contNS gojail.Jail, ifName string, res *current.Result) error {
@@ -40,6 +57,9 @@
 		if ipc.Interface == nil {
 			continue
 		}
+		if !validConfiguredNetwork(ipc.Address) {
+			return fmt.Errorf("invalid address for IP config %d", i)
+		}
 		idx := *ipc.Interface
 		if idx < 0 || idx >= len(res.Interfaces) || res.Interfaces[idx] == nil || res.Interfaces[idx].Name != ifName {
 			return fmt.Errorf("invalid interface reference %d for IP config %d", idx, i)
@@ -49,6 +69,9 @@
 		if route == nil {
 			return fmt.Errorf("null route at index %d", i)
 		}
+		if !validConfiguredNetwork(route.Dst) {
+			return fmt.Errorf("invalid destination for route %d", i)
+		}
 	}
 
 	var v4gw, v6gw net.IP
