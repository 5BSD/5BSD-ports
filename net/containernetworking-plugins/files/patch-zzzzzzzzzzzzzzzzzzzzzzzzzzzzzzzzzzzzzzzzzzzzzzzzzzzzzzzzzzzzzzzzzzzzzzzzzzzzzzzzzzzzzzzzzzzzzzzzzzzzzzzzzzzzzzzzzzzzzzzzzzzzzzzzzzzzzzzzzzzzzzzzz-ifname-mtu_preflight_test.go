--- plugins/freebsd/main/bridge/mtu_preflight_test.go
+++ plugins/freebsd/main/bridge/mtu_preflight_test.go
@@ -14,7 +14,7 @@
 	defer func() { addSetupBridge = old }()
 	called := false
 	addSetupBridge = func(*NetConf) (*net.Interface, *current.Interface, error) { called = true; return nil, nil, nil }
-	err := cmdAdd(&skel.CmdArgs{StdinData: []byte(`{"cniVersion":"1.0.0","name":"test","type":"bridge","mtu":-1}`)})
+	err := cmdAdd(&skel.CmdArgs{IfName: "eth0", StdinData: []byte(`{"cniVersion":"1.0.0","name":"test","type":"bridge","mtu":-1}`)})
 	if err == nil || !strings.Contains(err.Error(), "invalid MTU") || called {
 		t.Fatalf("err=%v bridge called=%v", err, called)
 	}
