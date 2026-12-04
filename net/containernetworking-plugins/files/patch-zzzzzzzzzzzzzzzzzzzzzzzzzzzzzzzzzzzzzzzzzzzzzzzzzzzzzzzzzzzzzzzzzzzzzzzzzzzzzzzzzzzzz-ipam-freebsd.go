--- pkg/ipam/ipam_freebsd.go
+++ pkg/ipam/ipam_freebsd.go
@@ -29,10 +29,12 @@
 func validConfiguredNetwork(n net.IPNet) bool {
 	mask := n.Mask
 	if n.IP.To4() != nil {
-		// net.IPNet.String and Contains use only the final four mask bytes
-		// when a mapped IPv4 address carries a 16-byte mask.
+		// Go renders mapped IPv4 using the last four mask bytes; require the
+		// first 96 bits to cover the entire mapped prefix so formatting cannot
+		// silently convert a broader IPv6 network into an IPv4 route.
 		if len(mask) == net.IPv6len {
-			mask = mask[12:]
+			ones, bits := mask.Size()
+			return bits == 128 && ones >= 96
 		}
 		_, bits := mask.Size()
 		return bits == 32
