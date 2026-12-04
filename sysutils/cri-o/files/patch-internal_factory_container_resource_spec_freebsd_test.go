--- /dev/null
+++ internal/factory/container/resource_spec_freebsd_test.go
@@ -0,0 +1,30 @@
+//go:build freebsd
+
+package container_test
+
+import (
+	"testing"
+
+	"github.com/cri-o/cri-o/internal/factory/container"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+func TestFreeBSDResourceSpecRejectsUnenforcedFields(t *testing.T) {
+	for _, tc := range []struct {
+		name string
+		r *types.LinuxContainerResources
+		want string
+	}{
+		{"hard memory", &types.LinuxContainerResources{MemoryLimitInBytes: 4096}, "FreeBSD hard memory limits are unsupported"},
+		{"memory swap", &types.LinuxContainerResources{MemorySwapLimitInBytes: 4096}, "FreeBSD memory-swap limits are unsupported"},
+		{"unified cgroup", &types.LinuxContainerResources{Unified: map[string]string{"memory.high": "1024"}}, "unified cgroup resources are unsupported on FreeBSD"},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			sut, err := container.New()
+			if err != nil { t.Fatal(err) }
+			err = sut.SpecSetLinuxContainerResources(tc.r, 0)
+			if err == nil || err.Error() != tc.want { t.Fatalf("error=%v want=%q", err, tc.want) }
+		})
+	}
+}
+
