--- /dev/null
+++ internal/config/apparmor/profile_freebsd_test.go
@@ -0,0 +1,25 @@
+package apparmor
+
+import (
+	"errors"
+	"testing"
+)
+
+func TestFreeBSDConfiguredAppArmorProfile(t *testing.T) {
+	if DefaultProfile != "unconfined" {
+		t.Fatalf("default implies enforcement: %q", DefaultProfile)
+	}
+	c := New()
+	for _, profile := range []string{"", "unconfined"} {
+		if err := c.LoadProfile(profile); err != nil {
+			t.Fatalf("unconfined %q: %v", profile, err)
+		}
+	}
+	for _, profile := range []string{"crio-default", "runtime/default", "localhost/custom", "custom", " "} {
+		t.Run(profile, func(t *testing.T) {
+			if err := c.LoadProfile(profile); !errors.Is(err, errors.ErrUnsupported) {
+				t.Fatalf("profile accepted or wrong error: %v", err)
+			}
+		})
+	}
+}
