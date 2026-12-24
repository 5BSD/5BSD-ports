--- internal/config/seccomp/seccomp_unsupported.go.orig
+++ internal/config/seccomp/seccomp_unsupported.go
@@ -4,6 +4,9 @@
 
 import (
 	"context"
+	"errors"
+	"fmt"
+	"runtime"
 
 	"github.com/opencontainers/runtime-tools/generate"
 	"go.podman.io/common/pkg/seccomp"
@@ -53,8 +56,13 @@
 }
 
 // LoadProfile can be used to load a seccomp profile from the provided path.
-// This method will not fail if seccomp is disabled.
+// On FreeBSD, an explicit profile is rejected because it cannot be enforced.
+// Other platforms retain the disabled-seccomp behavior.
 func (c *Config) LoadProfile(profilePath string) error {
+	if runtime.GOOS == "freebsd" && profilePath != "" {
+		return fmt.Errorf("seccomp profile %q cannot be enforced on FreeBSD: %w", profilePath, errors.ErrUnsupported)
+	}
+
 	return nil
 }
 
