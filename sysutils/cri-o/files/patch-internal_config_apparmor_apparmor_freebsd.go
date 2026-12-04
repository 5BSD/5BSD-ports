--- /dev/null
+++ internal/config/apparmor/apparmor_freebsd.go
@@ -0,0 +1,22 @@
+package apparmor
+
+import (
+	"errors"
+	"fmt"
+)
+
+// DefaultProfile describes the lack of AppArmor enforcement on FreeBSD.
+const DefaultProfile = "unconfined"
+
+// Config is the AppArmor configuration for a platform without AppArmor.
+type Config struct{ enabled bool }
+
+func New() *Config { return &Config{} }
+
+// LoadProfile rejects policies that this platform cannot enforce.
+func (c *Config) LoadProfile(profile string) error {
+	if profile == "" || profile == DefaultProfile {
+		return nil
+	}
+	return fmt.Errorf("AppArmor profile %q cannot be enforced on FreeBSD: %w", profile, errors.ErrUnsupported)
+}
