--- /dev/null
+++ internal/lib/resource_spec_other.go
@@ -0,0 +1,7 @@
+//go:build !freebsd
+
+package lib
+
+import rspec "github.com/opencontainers/runtime-spec/specs-go"
+
+func isolateResourceUpdateSpec(spec rspec.Spec) rspec.Spec { return spec }
