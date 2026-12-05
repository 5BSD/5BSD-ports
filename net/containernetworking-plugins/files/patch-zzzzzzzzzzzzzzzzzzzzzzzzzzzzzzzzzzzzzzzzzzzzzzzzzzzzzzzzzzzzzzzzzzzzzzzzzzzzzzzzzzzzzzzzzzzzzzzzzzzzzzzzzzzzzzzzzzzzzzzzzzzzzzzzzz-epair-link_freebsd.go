--- pkg/ip/link_freebsd.go
+++ pkg/ip/link_freebsd.go
@@ -129,11 +129,11 @@
 		cleanEpair(ifA.Name)
 		return nil, nil, fmt.Errorf("failed to set description interface %s: %v", ifA.Name, err)
 	}
-	if mtu != 0 {
-		if err := exec.Command("ifconfig", ifA.Name, "mtu", strconv.Itoa(mtu)).Run(); err != nil {
-			cleanEpair(ifA.Name)
-			return nil, nil, fmt.Errorf("failed to set mtu %d interface %s: %v", mtu, ifA.Name, err)
-		}
+	if err := setEpairMTUSnapshot(ifA, mtu, func(name string, mtu int) error {
+		return exec.Command("ifconfig", name, "mtu", strconv.Itoa(mtu)).Run()
+	}); err != nil {
+		cleanEpair(ifA.Name)
+		return nil, nil, err
 	}
 
 	ifB, err := epairInterfaceByName(epairB)
@@ -141,11 +141,11 @@
 		cleanEpair(ifA.Name)
 		return nil, nil, fmt.Errorf("failed to lookup interface %s: %v", epairB, err)
 	}
-	if mtu != 0 {
-		if err := exec.Command("ifconfig", ifB.Name, "mtu", strconv.Itoa(mtu)).Run(); err != nil {
-			cleanEpair(ifA.Name)
-			return nil, nil, fmt.Errorf("failed to set mtu %d interface %s: %v", mtu, ifB.Name, err)
-		}
+	if err := setEpairMTUSnapshot(ifB, mtu, func(name string, mtu int) error {
+		return exec.Command("ifconfig", name, "mtu", strconv.Itoa(mtu)).Run()
+	}); err != nil {
+		cleanEpair(ifA.Name)
+		return nil, nil, err
 	}
 	if mac != "" {
 		// On failure the name may no longer identify our interface. Preserve
@@ -217,3 +217,16 @@
 	}
 	return nil
 }
+
+// setEpairMTUSnapshot keeps returned metadata consistent with the successful
+// command. It is not proof against concurrent interface changes or replacement.
+func setEpairMTUSnapshot(iface *net.Interface, mtu int, set func(string, int) error) error {
+	if mtu == 0 {
+		return nil
+	}
+	if err := set(iface.Name, mtu); err != nil {
+		return fmt.Errorf("failed to set mtu %d interface %s: %v", mtu, iface.Name, err)
+	}
+	iface.MTU = mtu
+	return nil
+}
