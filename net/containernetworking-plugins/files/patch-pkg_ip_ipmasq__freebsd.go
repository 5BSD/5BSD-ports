--- pkg/ip/ipmasq_freebsd.go.orig
+++ pkg/ip/ipmasq_freebsd.go
@@ -25,7 +25,7 @@
 func SetupIPMasq(ipn *net.IPNet) error {
 	err := exec.Command("pfctl", "-t", "cni-nat", "-T", "add", ipn.IP.String()).Run()
 	if err != nil {
-		err = fmt.Errorf("error adding %s to cni-nat table: %v", ipn.IP.String())
+		err = fmt.Errorf("error adding %s to cni-nat table: %w", ipn.IP.String(), err)
 	}
 	return err
 }
@@ -34,7 +34,7 @@
 func TeardownIPMasq(ipn *net.IPNet) error {
 	err := exec.Command("pfctl", "-t", "cni-nat", "-T", "delete", ipn.IP.String()).Run()
 	if err != nil {
-		err = fmt.Errorf("error removing %s from cni-nat table: %v", ipn.IP.String())
+		err = fmt.Errorf("error removing %s from cni-nat table: %w", ipn.IP.String(), err)
 	}
 	return err
 }
