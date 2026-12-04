--- /dev/null
+++ pkg/ipam/address_test.go
@@ -0,0 +1,71 @@
+//go:build freebsd
+
+package ipam
+
+import (
+	"net"
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/containernetworking/cni/pkg/types"
+	current "github.com/containernetworking/cni/pkg/types/100"
+)
+
+func TestConfigureIfaceRejectsInvalidAddressBeforeMutation(t *testing.T) {
+	idx := 0
+	good := &current.IPConfig{Interface: &idx, Address: aliasAddress(t, "192.0.2.10/24")}
+	for _, tc := range []struct {
+		name   string
+		ips    []*current.IPConfig
+		routes []*types.Route
+	}{
+		{"missing later address", []*current.IPConfig{good, {Interface: &idx}}, nil},
+		{"noncontiguous later mask", []*current.IPConfig{good, {Interface: &idx, Address: net.IPNet{IP: net.ParseIP("192.0.2.11"), Mask: net.IPMask{255, 0, 255, 0}}}}, nil},
+		{"missing route destination", []*current.IPConfig{good}, []*types.Route{{}}},
+		{"wrong mask family", []*current.IPConfig{good}, []*types.Route{{Dst: net.IPNet{IP: net.ParseIP("2001:db8::1"), Mask: net.CIDRMask(24, 32)}}}},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			d := t.TempDir()
+			marker := filepath.Join(d, "called")
+			for _, name := range []string{"ifconfig", "route"} {
+				if err := os.WriteFile(filepath.Join(d, name), []byte("#!/bin/sh\n: > \"$MARKER\"\n"), 0700); err != nil {
+					t.Fatal(err)
+				}
+			}
+			t.Setenv("PATH", d)
+			t.Setenv("MARKER", marker)
+			r := &current.Result{Interfaces: []*current.Interface{{Name: "eth0"}}, IPs: tc.ips, Routes: tc.routes}
+			if err := ConfigureIface(aliasJail{}, "eth0", r); err == nil {
+				t.Fatal("invalid network accepted")
+			}
+			if _, err := os.Stat(marker); !os.IsNotExist(err) {
+				t.Fatalf("network mutation attempted: %v", err)
+			}
+		})
+	}
+}
+
+func TestConfiguredNetworkAcceptsDefaultAndHostPrefixes(t *testing.T) {
+	for _, value := range []string{"0.0.0.0/0", "::/0", "192.0.2.10/32", "2001:db8::1/128", "192.0.2.10/24", "2001:db8::1/64"} {
+		if !validConfiguredNetwork(aliasAddress(t, value)) {
+			t.Fatalf("valid network rejected: %s", value)
+		}
+	}
+}
+
+func TestMappedIPv4MasksUseGoNetworkSemantics(t *testing.T) {
+	for _, tc := range []struct {
+		prefix int
+		want   string
+	}{{96, "192.0.2.10/0"}, {120, "192.0.2.10/24"}, {128, "192.0.2.10/32"}} {
+		ipn := net.IPNet{IP: net.ParseIP("::ffff:192.0.2.10"), Mask: net.CIDRMask(tc.prefix, 128)}
+		if got := ipn.String(); got != tc.want || !validConfiguredNetwork(ipn) {
+			t.Fatalf("prefix %d produced %q valid=%v", tc.prefix, got, validConfiguredNetwork(ipn))
+		}
+	}
+	bad := net.IPNet{IP: net.ParseIP("::ffff:192.0.2.10"), Mask: net.IPMask{255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 0, 255, 0}}
+	if validConfiguredNetwork(bad) {
+		t.Fatal("noncontiguous effective IPv4 mask accepted")
+	}
+}
