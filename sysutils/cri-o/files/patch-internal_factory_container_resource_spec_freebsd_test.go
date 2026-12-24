--- /dev/null
+++ internal/factory/container/resource_spec_freebsd_test.go
@@ -0,0 +1,58 @@
+//go:build freebsd
+
+package container_test
+
+import (
+	"strings"
+	"testing"
+
+	"github.com/cri-o/cri-o/internal/factory/container"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+func TestFreeBSDResourceSpecRejectsUnenforcedFields(t *testing.T) {
+	for _, tc := range []struct {
+		name string
+		r    *types.LinuxContainerResources
+		want string
+	}{
+		{"memory swap", &types.LinuxContainerResources{MemorySwapLimitInBytes: 4096}, "FreeBSD memory-swap limits are unsupported"},
+		{"unified cgroup", &types.LinuxContainerResources{Unified: map[string]string{"memory.high": "1024"}}, "unified cgroup resources are unsupported on FreeBSD"},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			sut, err := container.New()
+			if err != nil {
+				t.Fatal(err)
+			}
+			err = sut.SpecSetLinuxContainerResources(tc.r, 0)
+			if err == nil || err.Error() != tc.want {
+				t.Fatalf("error=%v want=%q", err, tc.want)
+			}
+		})
+	}
+}
+
+// The standard memory limit reaches the OCI spec unchanged (the runtime and
+// kernel capability preflight decides whether it is enforced), and the
+// handler's container_min_memory still holds on FreeBSD (design C14).
+func TestFreeBSDResourceSpecPreservesHardMemoryForCapabilityPreflight(t *testing.T) {
+	const minMemory = 12 << 20
+	sut, err := container.New()
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err := sut.SpecSetLinuxContainerResources(&types.LinuxContainerResources{MemoryLimitInBytes: 64 << 20}, minMemory); err != nil {
+		t.Fatalf("standard memory limit rejected before runtime capability preflight: %v", err)
+	}
+	if got := sut.Spec().Config.Linux.Resources.Memory; got == nil || got.Limit == nil || *got.Limit != 64<<20 {
+		t.Fatalf("memory limit not in the spec: %+v", got)
+	}
+	sut, err = container.New()
+	if err != nil {
+		t.Fatal(err)
+	}
+	err = sut.SpecSetLinuxContainerResources(&types.LinuxContainerResources{MemoryLimitInBytes: 4096}, minMemory)
+	if err == nil || !strings.Contains(err.Error(), "too low; should be at least 12582912 bytes") {
+		t.Fatalf("a limit below container_min_memory was accepted: %v", err)
+	}
+}
