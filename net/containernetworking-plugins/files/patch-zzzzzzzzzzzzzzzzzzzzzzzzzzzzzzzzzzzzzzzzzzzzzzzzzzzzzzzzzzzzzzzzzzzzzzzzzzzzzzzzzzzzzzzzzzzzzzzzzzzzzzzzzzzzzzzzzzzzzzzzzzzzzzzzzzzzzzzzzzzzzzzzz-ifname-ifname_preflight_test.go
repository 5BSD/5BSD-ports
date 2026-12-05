--- /dev/null
+++ plugins/freebsd/main/bridge/ifname_preflight_test.go
@@ -0,0 +1,46 @@
+package main
+
+import (
+	"fmt"
+	"github.com/containernetworking/cni/pkg/skel"
+	current "github.com/containernetworking/cni/pkg/types/100"
+	"golang.org/x/sys/unix"
+	"net"
+	"strings"
+	"testing"
+)
+
+func TestInvalidIfnameBeforeBridge(t *testing.T) {
+	old := addSetupBridge
+	defer func() { addSetupBridge = old }()
+	called := false
+	addSetupBridge = func(*NetConf) (*net.Interface, *current.Interface, error) { called = true; return nil, nil, nil }
+	for _, name := range []string{"", strings.Repeat("a", unix.IFNAMSIZ), "eth\x000"} {
+		err := cmdAdd(&skel.CmdArgs{IfName: name, StdinData: []byte(`{"name":"test","type":"bridge"}`)})
+		if err == nil || called {
+			t.Fatalf("name=%q err=%v called=%v", name, err, called)
+		}
+	}
+}
+func TestInvalidIfnameDoesNotBlockDel(t *testing.T) {
+	if err := cmdDel(&skel.CmdArgs{IfName: "", StdinData: []byte(`{"cniVersion":"1.0.0","name":"test","type":"bridge"}`)}); err != nil {
+		t.Fatal(err)
+	}
+}
+
+func TestValidIfnameReachesBridge(t *testing.T) {
+	old := addSetupBridge
+	defer func() { addSetupBridge = old }()
+	called := false
+	addSetupBridge = func(*NetConf) (*net.Interface, *current.Interface, error) {
+		called = true
+		return nil, nil, fmt.Errorf("setup sentinel")
+	}
+	for _, name := range []string{"eth0", strings.Repeat("a", unix.IFNAMSIZ-1)} {
+		called = false
+		err := cmdAdd(&skel.CmdArgs{IfName: name, StdinData: []byte(`{"name":"test","type":"bridge"}`)})
+		if !called || err == nil || !strings.Contains(err.Error(), "setup sentinel") {
+			t.Fatalf("name=%q err=%v called=%v", name, err, called)
+		}
+	}
+}
