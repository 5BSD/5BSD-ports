--- /dev/null
+++ server/resource_memory_gating_freebsd_test.go
@@ -0,0 +1,96 @@
+package server
+
+import (
+	"strings"
+	"testing"
+
+	"github.com/cri-o/cri-o/internal/oci"
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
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
+// E5-3 review 1 H2: a pod memory limit the runtime enforces reaches the infra
+// container's OCI memory.limit (the pod domain), a pod without one gets none,
+// and without the capability it is refused, never dropped.  Red before the
+// fix: applyFreeBSDPodCPU set CPU only, so the composed 129 MiB was accepted
+// and the pod domain created unlimited.
+func TestFreeBSDPodMemoryReachesThePodDomain(t *testing.T) {
+	caps := oci.RDOMCaps{MemoryLimit: true}
+	cpu, err := freeBSDPodCPUWith(&types.LinuxContainerResources{CpuShares: 2, CpuQuota: -1, CpuPeriod: 100000, MemoryLimitInBytes: 128 << 20},
+		&types.LinuxContainerResources{MemoryLimitInBytes: 1 << 20}, caps)
+	if err != nil {
+		t.Fatal(err)
+	}
+	g, err := generate.New("freebsd")
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err := applyFreeBSDPodCPU(&g, cpu); err != nil {
+		t.Fatal(err)
+	}
+	if m := g.Config.Linux.Resources.Memory; m == nil || m.Limit == nil || *m.Limit != 129<<20 {
+		t.Fatalf("pod memory limit not in the infra spec: %+v", m)
+	}
+	cpu, err = freeBSDPodCPUWith(&types.LinuxContainerResources{CpuShares: 2, CpuQuota: -1, CpuPeriod: 100000},
+		&types.LinuxContainerResources{MemoryLimitInBytes: 1 << 20}, caps)
+	if err != nil || cpu.MemoryLimitInBytes != 0 {
+		t.Fatalf("overhead alone made a pod limit: %+v %v", cpu, err)
+	}
+	g, err = generate.New("freebsd")
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err := applyFreeBSDPodCPU(&g, cpu); err != nil {
+		t.Fatal(err)
+	}
+	if m := g.Config.Linux.Resources.Memory; m != nil && m.Limit != nil {
+		t.Fatalf("a pod without a limit got one: %d", *m.Limit)
+	}
+	if _, err := freeBSDPodCPUWith(&types.LinuxContainerResources{CpuShares: 2, MemoryLimitInBytes: 128 << 20}, nil, oci.RDOMCaps{}); err == nil {
+		t.Fatal("pod memory accepted without the capability")
+	}
+}
+
+// E5-3 review 1 H2: the memory section a pod update sends.  Red before the
+// fix: any positive composed memory was refused ("pod hard memory limits are
+// unsupported"), CPU-only resizes of such a pod included.
+func TestFreeBSDPodMemoryUpdateSection(t *testing.T) {
+	caps := oci.RDOMCaps{MemoryLimit: true}
+	if m := podMemoryUpdate(64<<20, caps); m.Limit == nil || *m.Limit != 64<<20 {
+		t.Fatalf("limit: %+v", m)
+	}
+	if m := podMemoryUpdate(0, caps); m.Limit == nil || *m.Limit != -1 {
+		t.Fatalf("no pod limit clears the pod domain's: %+v", m)
+	}
+	if m := podMemoryUpdate(0, oci.RDOMCaps{}); m.Limit != nil {
+		t.Fatalf("a runtime without memory limits must get no memory value: %+v", m)
+	}
+}
