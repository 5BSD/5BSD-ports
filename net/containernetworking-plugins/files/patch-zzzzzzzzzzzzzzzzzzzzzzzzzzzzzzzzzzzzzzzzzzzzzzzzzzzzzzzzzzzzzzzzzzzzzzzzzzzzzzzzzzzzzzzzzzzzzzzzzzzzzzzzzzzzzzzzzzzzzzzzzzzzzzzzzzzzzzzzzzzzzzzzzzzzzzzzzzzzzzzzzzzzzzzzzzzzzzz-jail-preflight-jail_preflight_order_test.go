--- /dev/null
+++ plugins/freebsd/main/bridge/jail_preflight_order_test.go
@@ -0,0 +1,51 @@
+package main
+
+import (
+	"errors"
+	"net"
+	"reflect"
+	"testing"
+
+	"github.com/containernetworking/cni/pkg/skel"
+	current "github.com/containernetworking/cni/pkg/types/100"
+	"github.com/gizahNL/gojail"
+)
+
+func TestJailPreflightSuccessfulOrder(t *testing.T) {
+	oldJ, oldB, oldE := addFindJail, addSetupBridge, addSetupEpair
+	defer func() { addFindJail, addSetupBridge, addSetupEpair = oldJ, oldB, oldE }()
+	var order []string
+	jail := l2TestJail{}
+	sentinel := errors.New("epair sentinel")
+	addFindJail = func(name string) (gojail.Jail, error) {
+		order = append(order, "jail")
+		if name != "pod" {
+			t.Fatalf("name=%q", name)
+		}
+		return jail, nil
+	}
+	addSetupBridge = func(*NetConf) (*net.Interface, *current.Interface, error) {
+		order = append(order, "bridge")
+		return &net.Interface{Name: "testbr"}, &current.Interface{Name: "testbr"}, nil
+	}
+	addSetupEpair = func(got gojail.Jail, br *net.Interface, name string, mtu, vlan int, mac string) (*current.Interface, *current.Interface, error) {
+		order = append(order, "epair")
+		if got != jail || br.Name != "testbr" || name != "eth0" {
+			t.Fatalf("unexpected arguments")
+		}
+		return nil, nil, sentinel
+	}
+	err := cmdAdd(&skel.CmdArgs{IfName: "eth0", Netns: "pod", StdinData: []byte(`{"cniVersion":"1.0.0","name":"test","type":"bridge"}`)})
+	if !errors.Is(err, sentinel) || !reflect.DeepEqual(order, []string{"jail", "bridge", "epair"}) {
+		t.Fatalf("err=%v order=%v", err, order)
+	}
+}
+func TestJailPreflightDoesNotAffectDel(t *testing.T) {
+	old := addFindJail
+	defer func() { addFindJail = old }()
+	addFindJail = func(string) (gojail.Jail, error) { t.Fatal("DEL attempted jail preflight"); return nil, nil }
+	err := cmdDel(&skel.CmdArgs{IfName: "eth0", Netns: "missing", StdinData: []byte(`{"cniVersion":"1.0.0","name":"test","type":"bridge"}`)})
+	if err != nil {
+		t.Fatal(err)
+	}
+}
