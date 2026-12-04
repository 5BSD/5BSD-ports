--- pkg/ipam/ipam_freebsd.go
+++ pkg/ipam/ipam_freebsd.go
@@ -27,10 +27,30 @@
 // ConfigureIface takes the result of IPAM plugin and
 // applies to the ifName interface
 func ConfigureIface(contNS gojail.Jail, ifName string, res *current.Result) error {
-	if len(res.Interfaces) == 0 {
+	if res == nil || len(res.Interfaces) == 0 {
 		return fmt.Errorf("no interfaces to configure")
 	}
 
+	// Validate the complete result before any interface mutation. A malformed
+	// later IP or route must not leave earlier addresses partly configured.
+	for i, ipc := range res.IPs {
+		if ipc == nil {
+			return fmt.Errorf("null IP config at index %d", i)
+		}
+		if ipc.Interface == nil {
+			continue
+		}
+		idx := *ipc.Interface
+		if idx < 0 || idx >= len(res.Interfaces) || res.Interfaces[idx] == nil || res.Interfaces[idx].Name != ifName {
+			return fmt.Errorf("invalid interface reference %d for IP config %d", idx, i)
+		}
+	}
+	for i, route := range res.Routes {
+		if route == nil {
+			return fmt.Errorf("null route at index %d", i)
+		}
+	}
+
 	var v4gw, v6gw net.IP
 	for _, ipc := range res.IPs {
 		if ipc.Interface == nil {
