--- /dev/null
+++ pkg/config/image_platform.go
@@ -0,0 +1,57 @@
+package config
+
+import (
+	"crypto/sha256"
+	"encoding/hex"
+	"encoding/json"
+	"fmt"
+	"runtime"
+)
+
+// RequiredImageOS is an administrator policy, not an OCI runtime capability.
+func (r *RuntimeHandler) ValidateRequiredImageOS() error {
+	if r.RequiredImageOS == "" {
+		return nil
+	}
+	if runtime.GOOS != "freebsd" || r.RequiredImageOS != "linux" {
+		return fmt.Errorf("required_image_os only supports linux on FreeBSD")
+	}
+	if r.InheritDefaultRuntime || r.RuntimePath == "" || len(r.PlatformRuntimePaths) != 0 || (r.RuntimeType != "" && r.RuntimeType != "oci") {
+		return fmt.Errorf("required_image_os needs a dedicated explicit OCI runtime without platform overrides or inheritance")
+	}
+	return nil
+}
+
+func (c *RuntimeConfig) RequiredImagePolicy(handler string) (string, string, error) {
+	name := handler
+	if name == "" {
+		name = c.DefaultRuntime
+	}
+	r := c.Runtimes[name]
+	if r == nil {
+		return "", "", fmt.Errorf("unknown runtime handler %q", name)
+	}
+	if err := r.ValidateRequiredImageOS(); err != nil {
+		return "", "", err
+	}
+	if r.RequiredImageOS == "" {
+		return "", "", nil
+	}
+	if handler == "" || name == c.DefaultRuntime {
+		return "", "", fmt.Errorf("required_image_os cannot be the implicit/default handler")
+	}
+	// Persist a versioned binding to administrative runtime selection. No binary
+	// integrity or protection against privileged administrators is implied.
+	data, _ := json.Marshal([]string{"v1", name, r.RequiredImageOS, runtime.GOARCH, r.RuntimePath, r.RuntimeRoot, r.RuntimeType, r.RuntimeConfigPath})
+	digest := sha256.Sum256(data)
+	return r.RequiredImageOS, "v1:" + hex.EncodeToString(digest[:]), nil
+}
+
+func hasRequiredImageOS(runtimes Runtimes) bool {
+	for _, r := range runtimes {
+		if r != nil && r.RequiredImageOS != "" {
+			return true
+		}
+	}
+	return false
+}
