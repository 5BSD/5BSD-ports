--- /dev/null
+++ pkg/config/apparmor_freebsd_test.go
@@ -0,0 +1,16 @@
+package config_test
+
+import (
+	"github.com/cri-o/cri-o/pkg/config"
+	"testing"
+)
+
+func TestFreeBSDDefaultAppArmorProfile(t *testing.T) {
+	c, err := config.DefaultConfig()
+	if err != nil {
+		t.Fatal(err)
+	}
+	if c.ApparmorProfile != "unconfined" {
+		t.Fatalf("default implies AppArmor enforcement: %q", c.ApparmorProfile)
+	}
+}
