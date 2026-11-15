--- /dev/null
+++ server/resource_update_freebsd_test.go
@@ -0,0 +1,39 @@
+package server
+
+import (
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"testing"
+)
+
+func TestValidatePlatformResourceUpdate(t *testing.T) {
+	cases := []struct {
+		name    string
+		linux   *types.LinuxContainerResources
+		windows *types.WindowsContainerResources
+		reject  bool
+	}{
+		{name: "absent"},
+		{name: "empty", linux: &types.LinuxContainerResources{}},
+		{name: "cpu affinity", linux: &types.LinuxContainerResources{CpusetCpus: "0-1"}},
+		{name: "runtime validates memory", linux: &types.LinuxContainerResources{MemoryLimitInBytes: 123}},
+		{name: "runtime validates quota", linux: &types.LinuxContainerResources{CpuQuota: 1000}},
+		{name: "positive oom", linux: &types.LinuxContainerResources{OomScoreAdj: 123}, reject: true},
+		{name: "negative oom", linux: &types.LinuxContainerResources{OomScoreAdj: -1000}, reject: true},
+		{name: "hugepages", linux: &types.LinuxContainerResources{HugepageLimits: []*types.HugepageLimit{{PageSize: "2MB", Limit: 1}}}, reject: true},
+		{name: "nil hugepage entry", linux: &types.LinuxContainerResources{HugepageLimits: []*types.HugepageLimit{nil}}, reject: true},
+		{name: "unified", linux: &types.LinuxContainerResources{Unified: map[string]string{"memory.max": "1024"}}, reject: true},
+		{name: "swap", linux: &types.LinuxContainerResources{MemorySwapLimitInBytes: 1024}, reject: true},
+		{name: "unlimited swap", linux: &types.LinuxContainerResources{MemorySwapLimitInBytes: -1}, reject: true},
+		{name: "windows empty", windows: &types.WindowsContainerResources{}, reject: true},
+		{name: "windows nonzero", windows: &types.WindowsContainerResources{CpuCount: 1}, reject: true},
+		{name: "mixed affinity oom", linux: &types.LinuxContainerResources{CpusetCpus: "0", OomScoreAdj: 100}, reject: true},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			err := validatePlatformResourceUpdate(tc.linux, tc.windows)
+			if (err != nil) != tc.reject {
+				t.Fatalf("rejected=%v, want %v: %v", err != nil, tc.reject, err)
+			}
+		})
+	}
+}
