--- /dev/null
+++ plugins/freebsd/main/bridge/jail_preflight_test.go
@@ -0,0 +1,31 @@
+package main
+
+import (
+	"errors"
+	"github.com/containernetworking/cni/pkg/skel"
+	current "github.com/containernetworking/cni/pkg/types/100"
+	gojail "github.com/gizahNL/gojail"
+	"net"
+	"testing"
+)
+
+func TestMissingJailDoesNotCreateBridge(t *testing.T) {
+	oldJail, oldBridge := addFindJail, addSetupBridge
+	defer func() { addFindJail, addSetupBridge = oldJail, oldBridge }()
+	missing := errors.New("jail missing")
+	called := false
+	addFindJail = func(name string) (gojail.Jail, error) {
+		if name != "missing" {
+			t.Fatalf("jail name=%s", name)
+		}
+		return nil, missing
+	}
+	addSetupBridge = func(*NetConf) (*net.Interface, *current.Interface, error) {
+		called = true
+		return nil, nil, errors.New("unexpected bridge")
+	}
+	err := cmdAdd(&skel.CmdArgs{IfName: "eth0", Netns: "missing", StdinData: []byte(`{"cniVersion":"1.0.0","name":"test","type":"bridge"}`)})
+	if !errors.Is(err, missing) || called {
+		t.Fatalf("err=%v bridge called=%v", err, called)
+	}
+}
