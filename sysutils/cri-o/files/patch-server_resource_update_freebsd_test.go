--- /dev/null
+++ server/resource_update_freebsd_test.go
@@ -0,0 +1,44 @@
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
+		{name: "memory node affinity", linux: &types.LinuxContainerResources{CpusetMems: "0"}, reject: true},
+		{name: "positive memory limit", linux: &types.LinuxContainerResources{MemoryLimitInBytes: 123}, reject: true},
+		{name: "negative memory limit", linux: &types.LinuxContainerResources{MemoryLimitInBytes: -1}, reject: true},
+		{name: "neutral CPU defaults", linux: &types.LinuxContainerResources{CpuShares: 2, CpuQuota: -1, CpuPeriod: 100000}},
+		{name: "nondefault CPU shares", linux: &types.LinuxContainerResources{CpuShares: 1024}, reject: true},
+		{name: "finite CPU quota", linux: &types.LinuxContainerResources{CpuQuota: 1000, CpuPeriod: 100000}, reject: true},
+		{name: "nondefault CPU period", linux: &types.LinuxContainerResources{CpuPeriod: 200000}, reject: true},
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
