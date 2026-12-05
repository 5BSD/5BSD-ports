--- plugins/freebsd/main/bridge/bridge.go.orig
+++ plugins/freebsd/main/bridge/bridge.go
@@ -601,11 +601,29 @@
 		return err
 	}
 
+	isLayer3 := n.IPAM.Type != ""
+	ipamDel := func() error {
+		if isLayer3 {
+			if err := ipam.ExecDel(n.IPAM.Type, args.StdinData); err != nil {
+				return err
+			}
+		}
+		return nil
+	}
+
 	if err := version.ParsePrevResult(&n.NetConf); err != nil {
+		// Best-effort IPAM cleanup even if the cached result is corrupt.
+		// Preserve both errors so callers know full cleanup was not proven.
+		if ipamErr := ipamDel(); ipamErr != nil {
+			return fmt.Errorf("invalid previous result: %v; IPAM cleanup: %w", err, ipamErr)
+		}
 		return err
 	}
+
+	// A previous result can be unavailable after an interrupted ADD or a
+	// lost runtime cache. IPAM DEL remains necessary and is idempotent.
 	if n.PrevResult == nil {
-		return nil
+		return ipamDel()
 	}
 
 	result, err := current.NewResultFromResult(n.PrevResult)
@@ -613,17 +631,6 @@
 		return err
 	}
 
-	isLayer3 := n.IPAM.Type != ""
-
-	ipamDel := func() error {
-		if isLayer3 {
-			if err := ipam.ExecDel(n.IPAM.Type, args.StdinData); err != nil {
-				return err
-			}
-		}
-		return nil
-	}
-
 	if args.Netns == "" {
 		return ipamDel()
 	}
