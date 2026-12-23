--- /dev/null
+++ server/resource_memory_gating_freebsd_test.go
@@ -0,0 +1,37 @@
+package server
+
+import (
+	"strings"
+	"testing"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"github.com/cri-o/cri-o/internal/oci"
+)
+
+func Test5BSDMemoryCreateGate(t *testing.T) {
+	r := &types.LinuxContainerResources{MemoryLimitInBytes: 64 << 20}
+	if err := validatePlatformResourceCreateWith(r, oci.RDOMCaps{}); err == nil || !strings.Contains(err.Error(), "unsupported") {
+		t.Fatalf("without capability: %v", err)
+	}
+	if err := validatePlatformResourceCreateWith(r, oci.RDOMCaps{MemoryLimit: true}); err != nil {
+		t.Fatalf("with capability: %v", err)
+	}
+	for _, limit := range []int64{-1, -2} {
+		if err := validatePlatformResourceCreateWith(&types.LinuxContainerResources{MemoryLimitInBytes: limit}, oci.RDOMCaps{MemoryLimit: true}); err == nil {
+			t.Fatalf("accepted negative limit %d", limit)
+		}
+	}
+}
+
+func Test5BSDMemoryUpdateGate(t *testing.T) {
+	r := &types.LinuxContainerResources{MemoryLimitInBytes: 64 << 20}
+	if err := validatePlatformResourceUpdateWith(r, nil, oci.RDOMCaps{}); err == nil || !strings.Contains(err.Error(), "unsupported") {
+		t.Fatalf("without capability: %v", err)
+	}
+	if err := validatePlatformResourceUpdateWith(r, nil, oci.RDOMCaps{MemoryLimit: true}); err != nil {
+		t.Fatalf("with capability: %v", err)
+	}
+	if err := validatePlatformResourceUpdateWith(&types.LinuxContainerResources{MemoryLimitInBytes: -1}, nil, oci.RDOMCaps{MemoryLimit: true}); err == nil {
+		t.Fatal("accepted negative memory limit")
+	}
+}
+