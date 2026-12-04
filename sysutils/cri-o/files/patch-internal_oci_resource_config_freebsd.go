--- /dev/null
+++ internal/oci/resource_config_freebsd.go
@@ -0,0 +1,82 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"encoding/json"
+	"fmt"
+	"os"
+	"path/filepath"
+
+	"go.podman.io/storage/pkg/ioutils"
+	"k8s.io/utils/cpuset"
+)
+
+// persistCPUSetConfig updates only the supported CPU placement field. Preserve
+// unknown OCI fields rather than round-tripping through a narrower Go spec.
+// The caller holds the container operation lock across runtime update and save.
+func persistCPUSetConfig(path, cpus string) error {
+	if cpus == "" {
+		return nil
+	}
+	if _, err := cpuset.Parse(cpus); err != nil {
+		return fmt.Errorf("invalid CPU set: %w", err)
+	}
+	info, err := os.Lstat(path)
+	if err != nil {
+		return err
+	}
+	if !info.Mode().IsRegular() {
+		return fmt.Errorf("OCI configuration is not a regular file")
+	}
+	data, err := os.ReadFile(path)
+	if err != nil {
+		return err
+	}
+	var root map[string]json.RawMessage
+	if err := json.Unmarshal(data, &root); err != nil {
+		return err
+	}
+	if root == nil {
+		return fmt.Errorf("OCI configuration is null")
+	}
+	var update func(map[string]json.RawMessage, []string) error
+	update = func(object map[string]json.RawMessage, keys []string) error {
+		key := keys[0]
+		if len(keys) == 1 {
+			object[key], err = json.Marshal(cpus)
+			return err
+		}
+		child := map[string]json.RawMessage{}
+		if raw, exists := object[key]; exists {
+			if err := json.Unmarshal(raw, &child); err != nil {
+				return fmt.Errorf("invalid OCI %s: %w", key, err)
+			}
+			if child == nil {
+				return fmt.Errorf("OCI %s is null", key)
+			}
+		}
+		if err := update(child, keys[1:]); err != nil {
+			return err
+		}
+		object[key], err = json.Marshal(child)
+		return err
+	}
+	if err := update(root, []string{"linux", "resources", "cpu", "cpus"}); err != nil {
+		return err
+	}
+	data, err = json.Marshal(root)
+	if err != nil {
+		return err
+	}
+	directory, err := os.Open(filepath.Dir(path))
+	if err != nil {
+		return err
+	}
+	defer directory.Close()
+	// Do not inherit a global NoSync option for acknowledged resource updates.
+	if err := ioutils.AtomicWriteFileWithOpts(path, data, info.Mode().Perm(), &ioutils.AtomicFileWriterOptions{}); err != nil {
+		return err
+	}
+	return directory.Sync()
+}
