--- /dev/null
+++ pkg/ip/link_freebsd_regression_test.go
@@ -0,0 +1,55 @@
+package ip
+
+import (
+	"errors"
+	"net"
+	"os"
+	"os/exec"
+	"path/filepath"
+	"strings"
+	"testing"
+)
+
+func TestMakeEpairLookupFailureCleansRenamedInterface(t *testing.T) {
+	name := "vnetfe987654"
+	if _, err := net.InterfaceByName(name); err == nil {
+		t.Skip("test name exists")
+	}
+	d := t.TempDir()
+	log := filepath.Join(d, "commands")
+	script := "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$COMMAND_LOG\"\nif [ \"$*\" = 'epair create' ]; then echo epair77a; fi\n"
+	if err := os.WriteFile(filepath.Join(d, "ifconfig"), []byte(script), 0700); err != nil {
+		t.Fatal(err)
+	}
+	t.Setenv("PATH", d)
+	t.Setenv("COMMAND_LOG", log)
+	if _, _, err := makeEpair("eth0", name, 0, "", nil); err == nil {
+		t.Fatal("expected lookup error")
+	}
+	data, err := os.ReadFile(log)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if !strings.Contains(string(data), name+" destroy") {
+		t.Fatalf("renamed interface not cleaned: %s", data)
+	}
+}
+
+func TestMasqueradeErrorsPreserveCommandFailure(t *testing.T) {
+	d := t.TempDir()
+	if err := os.WriteFile(filepath.Join(d, "pfctl"), []byte("#!/bin/sh\nexit 7\n"), 0700); err != nil {
+		t.Fatal(err)
+	}
+	t.Setenv("PATH", d)
+	_, network, err := net.ParseCIDR("192.0.2.2/24")
+	if err != nil {
+		t.Fatal(err)
+	}
+	for _, fn := range []func(*net.IPNet) error{SetupIPMasq, TeardownIPMasq} {
+		err := fn(network)
+		var exit *exec.ExitError
+		if err == nil || !errors.As(err, &exit) || exit.ExitCode() != 7 || strings.Contains(err.Error(), "%!") {
+			t.Fatalf("expected wrapped pfctl failure, got %v", err)
+		}
+	}
+}
