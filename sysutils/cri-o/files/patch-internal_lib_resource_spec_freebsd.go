--- /dev/null
+++ internal/lib/resource_spec_freebsd.go
@@ -0,0 +1,35 @@
+//go:build freebsd
+
+package lib
+
+import (
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+	"maps"
+)
+
+// isolateResourceUpdateSpec copies the branches modified by
+// UpdateContainerLinuxResources. Spec returns a shallow snapshot: changing
+// those branches in place also changes snapshots held by existing readers.
+// Unmodified branches and scalar pointees remain shared and are never written.
+func isolateResourceUpdateSpec(spec rspec.Spec) rspec.Spec {
+	if spec.Linux == nil {
+		return spec
+	}
+	linux := *spec.Linux
+	spec.Linux = &linux
+	if linux.Resources == nil {
+		return spec
+	}
+	resources := *linux.Resources
+	linux.Resources = &resources
+	if resources.CPU != nil {
+		cpu := *resources.CPU
+		resources.CPU = &cpu
+	}
+	if resources.Memory != nil {
+		memory := *resources.Memory
+		resources.Memory = &memory
+	}
+	resources.Unified = maps.Clone(resources.Unified)
+	return spec
+}
