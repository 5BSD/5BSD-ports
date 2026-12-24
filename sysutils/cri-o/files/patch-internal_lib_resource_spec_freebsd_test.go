--- /dev/null
+++ internal/lib/resource_spec_freebsd_test.go
@@ -0,0 +1,63 @@
+//go:build freebsd
+
+package lib
+
+import (
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+	"reflect"
+	"testing"
+)
+
+func TestResourceUpdateSpecDoesNotMutatePublishedSnapshot(t *testing.T) {
+	shares, quota, period, memory, swap := uint64(2), int64(3), uint64(4), int64(5), int64(6)
+	original := rspec.Spec{Linux: &rspec.Linux{Resources: &rspec.LinuxResources{
+		CPU:     &rspec.LinuxCPU{Cpus: "0", Mems: "0", Shares: &shares, Quota: &quota, Period: &period},
+		Memory:  &rspec.LinuxMemory{Limit: &memory, Swap: &swap},
+		Unified: map[string]string{"original": "value"},
+	}}}
+	updated := isolateResourceUpdateSpec(original)
+	if !reflect.DeepEqual(original, updated) {
+		t.Fatal("copy changed resource values")
+	}
+	replacement := int64(99)
+	replacementUnsigned := uint64(99)
+	updated.Linux.Resources.CPU.Cpus = "1"
+	updated.Linux.Resources.CPU.Mems = "1"
+	updated.Linux.Resources.CPU.Shares = &replacementUnsigned
+	updated.Linux.Resources.CPU.Quota = &replacement
+	updated.Linux.Resources.CPU.Period = &replacementUnsigned
+	updated.Linux.Resources.Memory.Limit = &replacement
+	updated.Linux.Resources.Memory.Swap = &replacement
+	updated.Linux.Resources.Unified["original"] = "changed"
+	updated.Linux.Resources.Unified["new"] = "value"
+	cpu := original.Linux.Resources.CPU
+	mem := original.Linux.Resources.Memory
+	if cpu.Cpus != "0" || cpu.Mems != "0" || *cpu.Shares != 2 || *cpu.Quota != 3 || *cpu.Period != 4 || *mem.Limit != 5 || *mem.Swap != 6 {
+		t.Fatal("resource update changed the old snapshot")
+	}
+	if !reflect.DeepEqual(original.Linux.Resources.Unified, map[string]string{"original": "value"}) {
+		t.Fatal("resource update changed the old unified map")
+	}
+}
+
+func TestResourceUpdateSpecPreservesAbsentBranches(t *testing.T) {
+	for _, original := range []rspec.Spec{
+		{}, {Linux: &rspec.Linux{}}, {Linux: &rspec.Linux{Resources: &rspec.LinuxResources{}}},
+	} {
+		updated := isolateResourceUpdateSpec(original)
+		if !reflect.DeepEqual(original, updated) {
+			t.Fatal("copy changed absent branches")
+		}
+		if updated.Linux == nil {
+			updated.Linux = &rspec.Linux{}
+		}
+		if updated.Linux.Resources == nil {
+			updated.Linux.Resources = &rspec.LinuxResources{}
+		}
+		updated.Linux.Resources.CPU = &rspec.LinuxCPU{Cpus: "1"}
+		updated.Linux.Resources.Memory = &rspec.LinuxMemory{}
+		if original.Linux != nil && original.Linux.Resources != nil && (original.Linux.Resources.CPU != nil || original.Linux.Resources.Memory != nil) {
+			t.Fatal("initializing update branches modified old snapshot")
+		}
+	}
+}
