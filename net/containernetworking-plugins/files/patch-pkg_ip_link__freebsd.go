--- pkg/ip/link_freebsd.go.orig
+++ pkg/ip/link_freebsd.go
@@ -46,7 +46,7 @@
 	}
 	ifA, err := net.InterfaceByName(hostName)
 	if err != nil {
-		cleanEpair(ifA.Name)
+		cleanEpair(hostName)
 		return nil, nil, fmt.Errorf("failed to lookup interface %s: %v", hostName, err)
 	}
 	if err := exec.Command("ifconfig", ifA.Name, "description", fmt.Sprintf("associated with jail: %s as nic: %s", contNS.Name(), contName)).Run(); err != nil {
