--- plugins/freebsd/main/bridge/isolation_guard_test.go
+++ plugins/freebsd/main/bridge/isolation_guard_test.go
@@ -26,7 +26,7 @@
 	for _, tc := range tests {
 		t.Run(tc.name, func(t *testing.T) {
 			before := calls
-			err := cmdAdd(&skel.CmdArgs{StdinData: []byte(tc.config)})
+			err := cmdAdd(&skel.CmdArgs{IfName: "eth0", StdinData: []byte(tc.config)})
 			if err == nil || !strings.Contains(err.Error(), tc.want) {
 				t.Fatalf("ADD error = %v", err)
 			}
@@ -72,7 +72,7 @@
 		t.Run(tc.field, func(t *testing.T) {
 			cfg := `{"cniVersion":"1.0.0","name":"test","type":"bridge",` + tc.field + `}`
 			before := calls
-			err := cmdAdd(&skel.CmdArgs{StdinData: []byte(cfg)})
+			err := cmdAdd(&skel.CmdArgs{IfName: "eth0", StdinData: []byte(cfg)})
 			if err == nil {
 				t.Fatal("expected error or setup sentinel")
 			}
