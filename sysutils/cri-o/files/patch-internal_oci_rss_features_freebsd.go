--- /dev/null
+++ internal/oci/rss_features_freebsd.go
@@ -0,0 +1,32 @@
+package oci
+
+import (
+	"context"
+	"encoding/json"
+	"fmt"
+	"os/exec"
+	"time"
+)
+
+func validateRSSFeatures(data []byte) error {
+	var features struct {
+		Annotations map[string]string `json:"annotations"`
+	}
+	if err := json.Unmarshal(data, &features); err != nil {
+		return fmt.Errorf("decode RSS runtime features: %w", err)
+	}
+	if features.Annotations["io.5bsd.resources.rss.max"] != "1" {
+		return fmt.Errorf("runtime does not advertise 5BSD RSS limit support")
+	}
+	return nil
+}
+
+func requireRSSRuntime(ctx context.Context, path string) error {
+	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
+	defer cancel()
+	data, err := exec.CommandContext(ctx, path, "features").Output()
+	if err != nil {
+		return fmt.Errorf("query RSS runtime support: %w", err)
+	}
+	return validateRSSFeatures(data)
+}
