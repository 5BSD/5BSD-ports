--- /dev/null
+++ internal/oci/resource_persist_other.go
@@ -0,0 +1,7 @@
+//go:build !freebsd
+
+package oci
+
+import rspec "github.com/opencontainers/runtime-spec/specs-go"
+
+func (c *Container) persistPlatformResourceUpdate(_ *rspec.LinuxResources) error { return nil }
