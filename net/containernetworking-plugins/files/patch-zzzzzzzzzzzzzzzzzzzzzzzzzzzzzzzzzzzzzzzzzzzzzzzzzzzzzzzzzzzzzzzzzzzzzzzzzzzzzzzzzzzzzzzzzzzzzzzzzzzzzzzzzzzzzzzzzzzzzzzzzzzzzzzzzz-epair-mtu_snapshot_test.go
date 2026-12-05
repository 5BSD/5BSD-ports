--- /dev/null
+++ pkg/ip/mtu_snapshot_test.go
@@ -0,0 +1,31 @@
+//go:build freebsd
+
+package ip
+
+import (
+	"errors"
+	"net"
+	"testing"
+)
+
+func TestEpairMTUSnapshot(t *testing.T) {
+	iface := &net.Interface{Name: "epair0b", MTU: 1500}
+	calls := 0
+	set := func(name string, mtu int) error {
+		calls++
+		if name != "epair0b" || mtu != 1400 {
+			t.Fatalf("name=%s mtu=%d", name, mtu)
+		}
+		return nil
+	}
+	if err := setEpairMTUSnapshot(iface, 0, set); err != nil || calls != 0 || iface.MTU != 1500 {
+		t.Fatal(err, calls, iface.MTU)
+	}
+	if err := setEpairMTUSnapshot(iface, 1400, set); err != nil || calls != 1 || iface.MTU != 1400 {
+		t.Fatal(err, calls, iface.MTU)
+	}
+	err := setEpairMTUSnapshot(iface, 1300, func(string, int) error { return errors.New("failure") })
+	if err == nil || iface.MTU != 1400 {
+		t.Fatal(err, iface.MTU)
+	}
+}
