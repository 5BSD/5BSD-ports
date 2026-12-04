--- pkg/ipam/address_test.go
+++ pkg/ipam/address_test.go
@@ -3,9 +3,11 @@
 package ipam
 
 import (
+	"fmt"
 	"net"
 	"os"
 	"path/filepath"
+	"strings"
 	"testing"
 
 	"github.com/containernetworking/cni/pkg/types"
@@ -69,3 +71,57 @@
 		t.Fatal("noncontiguous effective IPv4 mask accepted")
 	}
 }
+
+func TestMappedIPv4JSONCommandsAndInvalidPrefixes(t *testing.T) {
+	for _, tc := range []struct {
+		cidr     string
+		valid    bool
+		expected string
+	}{
+		{"::ffff:192.0.2.10/96", true, "192.0.2.10/0"},
+		{"::ffff:192.0.2.10/120", true, "192.0.2.10/24"},
+		{"::ffff:192.0.2.10/128", true, "192.0.2.10/32"},
+		{"::ffff:192.0.2.10/64", false, ""},
+	} {
+		t.Run(tc.cidr, func(t *testing.T) {
+			d := t.TempDir()
+			log := filepath.Join(d, "calls")
+			for _, name := range []string{"ifconfig", "route"} {
+				if err := os.WriteFile(filepath.Join(d, name), []byte("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$CALLS\"\n"), 0700); err != nil {
+					t.Fatal(err)
+				}
+			}
+			t.Setenv("PATH", d)
+			t.Setenv("CALLS", log)
+			raw := fmt.Sprintf(`{"cniVersion":"1.0.0","interfaces":[{"name":"eth0"}],"ips":[{"interface":0,"address":%q}],"routes":[{"dst":%q}]}`, tc.cidr, tc.cidr)
+			value, err := current.NewResult([]byte(raw))
+			if err != nil {
+				t.Fatal(err)
+			}
+			err = ConfigureIface(aliasJail{}, "eth0", value.(*current.Result))
+			if !tc.valid {
+				if err == nil {
+					t.Fatal("invalid mapped prefix accepted")
+				}
+				if _, e := os.Stat(log); !os.IsNotExist(e) {
+					t.Fatalf("command executed: %v", e)
+				}
+				return
+			}
+			if err != nil {
+				t.Fatal(err)
+			}
+			b, e := os.ReadFile(log)
+			if e != nil {
+				t.Fatal(e)
+			}
+			if !strings.Contains(string(b), "inet "+tc.expected+" alias") || !strings.Contains(string(b), "-4 add -net "+tc.expected+" -iface eth0") {
+				t.Fatalf("unexpected commands: %s", b)
+			}
+		})
+	}
+	invalid := net.IPMask{255, 255, 0, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 0}
+	if validConfiguredNetwork(net.IPNet{IP: net.ParseIP("::ffff:192.0.2.10"), Mask: invalid}) {
+		t.Fatal("noncontiguous upper mask accepted")
+	}
+}
