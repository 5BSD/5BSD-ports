--- plugins/freebsd/main/bridge/isolation_guard_test.go
+++ plugins/freebsd/main/bridge/isolation_guard_test.go
@@ -8,12 +8,14 @@
 
 	"github.com/containernetworking/cni/pkg/skel"
 	current "github.com/containernetworking/cni/pkg/types/100"
+	gojail "github.com/gizahNL/gojail"
 )
 
 func TestUnsupportedIsolationRejectedBeforeBridgeSetup(t *testing.T) {
 	sentinel := errors.New("setup reached")
-	old := addSetupBridge
-	defer func() { addSetupBridge = old }()
+	old, oldJail := addSetupBridge, addFindJail
+	defer func() { addSetupBridge, addFindJail = old, oldJail }()
+	addFindJail = func(string) (gojail.Jail, error) { return nil, nil }
 	calls := 0
 	addSetupBridge = func(*NetConf) (*net.Interface, *current.Interface, error) { calls++; return nil, nil, sentinel }
 	tests := []struct{ name, config, want string }{
@@ -51,8 +53,9 @@
 }
 
 func TestAdditionalUnsupportedIsolationOptions(t *testing.T) {
-	old := addSetupBridge
-	defer func() { addSetupBridge = old }()
+	old, oldJail := addSetupBridge, addFindJail
+	defer func() { addSetupBridge, addFindJail = old, oldJail }()
+	addFindJail = func(string) (gojail.Jail, error) { return nil, nil }
 	calls := 0
 	addSetupBridge = func(*NetConf) (*net.Interface, *current.Interface, error) {
 		calls++
