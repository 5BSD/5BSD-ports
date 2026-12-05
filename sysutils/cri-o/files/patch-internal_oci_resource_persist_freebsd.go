--- /dev/null
+++ internal/oci/resource_persist_freebsd.go
@@ -0,0 +1,15 @@
+//go:build freebsd
+
+package oci
+
+import (
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+	"path/filepath"
+)
+
+func (c *Container) persistPlatformResourceUpdate(resources *rspec.LinuxResources) error {
+	if resources == nil || resources.CPU == nil {
+		return nil
+	}
+	return persistCPUSetConfig(filepath.Join(c.dir, "config.json"), resources.CPU.Cpus)
+}
