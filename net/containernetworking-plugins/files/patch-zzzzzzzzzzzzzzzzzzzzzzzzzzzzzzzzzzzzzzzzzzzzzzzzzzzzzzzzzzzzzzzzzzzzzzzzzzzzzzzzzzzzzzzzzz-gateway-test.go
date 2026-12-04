--- /dev/null
+++ pkg/ipam/gateway_test.go
@@ -0,0 +1,103 @@
+//go:build freebsd
+
+package ipam
+
+import (
+	"fmt"
+	"net"
+	"os"
+	"path/filepath"
+	"strings"
+	"testing"
+
+	current "github.com/containernetworking/cni/pkg/types/100"
+)
+
+func TestGatewayValidationThroughCNIJSON(t *testing.T) {
+	for _, tc := range []struct {
+		name, ip, ipgw, dst, routegw, want string
+		valid                              bool
+	}{
+		{"nil ipv6 direct", "2001:db8::10/64", "", "2001:db8:1::/64", "", "-6 add -net 2001:db8:1::/64 -iface eth0", true},
+		{"nil direct", "192.0.2.10/24", "", "198.51.100.0/24", "", "-4 add -net 198.51.100.0/24 -iface eth0", true},
+		{"ipv4 fallback", "192.0.2.10/24", "192.0.2.1", "198.51.100.0/24", "", "-4 add -net 198.51.100.0/24 192.0.2.1", true},
+		{"ipv4 explicit", "192.0.2.10/24", "192.0.2.1", "198.51.100.0/24", "192.0.2.2", "-4 add -net 198.51.100.0/24 192.0.2.2", true},
+		{"ipv6 link local", "2001:db8::10/64", "fe80::1", "2001:db8:1::/64", "fe80::2", "-6 add -net 2001:db8:1::/64 fe80::2", true},
+		{"mapped gateway", "192.0.2.10/24", "::ffff:192.0.2.1", "198.51.100.0/24", "::ffff:192.0.2.2", "-4 add -net 198.51.100.0/24 192.0.2.2", true},
+		{"wrong IP gateway", "192.0.2.10/24", "2001:db8::1", "198.51.100.0/24", "", "", false},
+		{"wrong route gateway", "192.0.2.10/24", "", "198.51.100.0/24", "2001:db8::1", "", false},
+		{"ipv6 route wrong gateway", "2001:db8::10/64", "", "2001:db8:1::/64", "192.0.2.1", "", false},
+		{"mapped is ipv4", "2001:db8::10/64", "::ffff:192.0.2.1", "2001:db8:1::/64", "", "", false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			d := t.TempDir()
+			log := filepath.Join(d, "calls")
+			for _, name := range []string{"ifconfig", "route"} {
+				if err := os.WriteFile(filepath.Join(d, name), []byte("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$CALLS\"\n"), 0700); err != nil {
+					t.Fatal(err)
+				}
+			}
+			t.Setenv("PATH", d)
+			t.Setenv("CALLS", log)
+			ipgw, routegw := "", ""
+			if tc.ipgw != "" {
+				ipgw = fmt.Sprintf(`,"gateway":%q`, tc.ipgw)
+			}
+			if tc.routegw != "" {
+				routegw = fmt.Sprintf(`,"gw":%q`, tc.routegw)
+			}
+			raw := fmt.Sprintf(`{"cniVersion":"1.0.0","interfaces":[{"name":"eth0"}],"ips":[{"interface":0,"address":%q%s}],"routes":[{"dst":%q%s}]}`, tc.ip, ipgw, tc.dst, routegw)
+			value, err := current.NewResult([]byte(raw))
+			if err != nil {
+				t.Fatal(err)
+			}
+			err = ConfigureIface(aliasJail{}, "eth0", value.(*current.Result))
+			if !tc.valid {
+				if err == nil {
+					t.Fatal("invalid gateway accepted")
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
+			if !strings.Contains(string(b), tc.want) {
+				t.Fatalf("missing %q in %s", tc.want, b)
+			}
+		})
+	}
+	if validGateway(net.IP{}, net.ParseIP("192.0.2.1")) {
+		t.Fatal("non-nil invalid gateway accepted")
+	}
+}
+
+func TestExplicitNullGatewaysRemainDirect(t *testing.T) {
+	d := t.TempDir()
+	log := filepath.Join(d, "calls")
+	for _, name := range []string{"ifconfig", "route"} {
+		if err := os.WriteFile(filepath.Join(d, name), []byte("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$CALLS\"\n"), 0700); err != nil {
+			t.Fatal(err)
+		}
+	}
+	t.Setenv("PATH", d)
+	t.Setenv("CALLS", log)
+	raw := `{"cniVersion":"1.0.0","interfaces":[{"name":"eth0"}],"ips":[{"interface":0,"address":"2001:db8::10/64","gateway":null}],"routes":[{"dst":"2001:db8:1::/64","gw":null}]}`
+	value, err := current.NewResult([]byte(raw))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err = ConfigureIface(aliasJail{}, "eth0", value.(*current.Result)); err != nil {
+		t.Fatal(err)
+	}
+	b, err := os.ReadFile(log)
+	if err != nil || !strings.Contains(string(b), "-6 add -net 2001:db8:1::/64 -iface eth0") {
+		t.Fatalf("unexpected commands %q: %v", b, err)
+	}
+}
