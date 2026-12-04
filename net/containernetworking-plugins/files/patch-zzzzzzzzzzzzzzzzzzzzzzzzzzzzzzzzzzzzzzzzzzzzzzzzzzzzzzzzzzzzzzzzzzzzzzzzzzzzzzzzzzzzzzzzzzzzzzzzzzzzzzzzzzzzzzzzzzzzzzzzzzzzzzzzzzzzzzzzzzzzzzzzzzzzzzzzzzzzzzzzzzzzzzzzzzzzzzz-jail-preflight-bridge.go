--- plugins/freebsd/main/bridge/bridge.go
+++ plugins/freebsd/main/bridge/bridge.go
@@ -545,14 +545,14 @@
 		n.IsGW = true
 	}
 
+	jail, err := addFindJail(args.Netns)
+	if err != nil {
+		return fmt.Errorf("failed to find jail %s: %w", args.Netns, err)
+	}
+
 	br, brInterface, err := addSetupBridge(n)
 	if err != nil {
 		return fmt.Errorf("failed in setupBridge: %v", err)
-	}
-
-	jail, err := addFindJail(args.Netns)
-	if err != nil {
-		return fmt.Errorf("failed to find jail %s: %v", args.Netns, err)
 	}
 
 	hostInterface, containerInterface, err := addSetupEpair(jail, br, args.IfName, n.MTU, n.Vlan, n.mac)
