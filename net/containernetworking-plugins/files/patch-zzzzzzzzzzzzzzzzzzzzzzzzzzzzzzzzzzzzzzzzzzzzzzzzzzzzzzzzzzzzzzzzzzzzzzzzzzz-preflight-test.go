--- /dev/null
+++ pkg/ipam/preflight_test.go
@@ -0,0 +1,45 @@
+//go:build freebsd
+
+package ipam
+
+import (
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/containernetworking/cni/pkg/types"
+	current "github.com/containernetworking/cni/pkg/types/100"
+)
+
+func TestConfigureIfaceRejectsMalformedResultBeforeMutation(t *testing.T) {
+	idx := 0
+	good := &current.IPConfig{Interface: &idx, Address: aliasAddress(t, "192.0.2.10/24")}
+	for _, tc := range []struct {
+		name   string
+		result *current.Result
+	}{
+		{"nil result", nil},
+		{"null later IP", &current.Result{Interfaces: []*current.Interface{{Name: "eth0"}}, IPs: []*current.IPConfig{good, nil}}},
+		{"null referenced interface", &current.Result{Interfaces: []*current.Interface{nil}, IPs: []*current.IPConfig{good}}},
+		{"invalid later reference", &current.Result{Interfaces: []*current.Interface{{Name: "eth0"}}, IPs: []*current.IPConfig{good, {Interface: current.Int(1), Address: aliasAddress(t, "192.0.2.11/24")}}}},
+		{"null later route", &current.Result{Interfaces: []*current.Interface{{Name: "eth0"}}, IPs: []*current.IPConfig{good}, Routes: []*types.Route{nil}}},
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
+			if err := ConfigureIface(aliasJail{}, "eth0", tc.result); err == nil {
+				t.Fatal("malformed result accepted")
+			}
+			if _, err := os.Stat(marker); !os.IsNotExist(err) {
+				t.Fatalf("network mutation attempted: %v", err)
+			}
+		})
+	}
+}
