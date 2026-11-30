--- /dev/null
+++ server/container_rss_freebsd_test.go
@@ -0,0 +1,73 @@
+package server
+
+import (
+	"context"
+	"encoding/json"
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"strings"
+	"testing"
+)
+
+func Test5BSDCreateResourceRejectBeforeServerAccess(t *testing.T) {
+	for _, tc := range []struct {
+		name      string
+		resources *types.LinuxContainerResources
+		want      string
+	}{
+		{"memory", &types.LinuxContainerResources{MemoryLimitInBytes: 67108864}, "memory"},
+		{"negative memory", &types.LinuxContainerResources{MemoryLimitInBytes: -1}, "memory"},
+		{"quota", &types.LinuxContainerResources{CpuQuota: 50000}, "quota"},
+		{"unlimited quota sentinel", &types.LinuxContainerResources{CpuQuota: -1}, "quota"},
+		{"period", &types.LinuxContainerResources{CpuPeriod: 100000}, "period"},
+		{"minimum kubelet shares", &types.LinuxContainerResources{CpuShares: 2}, "shares"},
+		{"mixed cpuset memory", &types.LinuxContainerResources{CpusetCpus: "0", MemoryLimitInBytes: 1}, "memory"},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			req := &types.CreateContainerRequest{Config: &types.ContainerConfig{Image: &types.ImageSpec{Image: "unused"}, Linux: &types.LinuxContainerConfig{Resources: tc.resources}}, SandboxConfig: &types.PodSandboxConfig{Metadata: &types.PodSandboxMetadata{}}}
+			// A nil Server makes any access to storage/config/runtime fail the test.
+			var s *Server
+			_, err := s.CreateContainer(context.Background(), req)
+			if err == nil || !strings.Contains(err.Error(), tc.want) {
+				t.Fatalf("got %v", err)
+			}
+		})
+	}
+}
+
+func Test5BSDCreateResourceFinalSpec(t *testing.T) {
+	limit, quota, shares, period := int64(67108864), int64(50000), uint64(2), uint64(100000)
+	for _, tc := range []struct {
+		name string
+		cri  *types.LinuxContainerResources
+		oci  *rspec.LinuxResources
+		bad  bool
+	}{
+		{"empty", nil, nil, false},
+		{"cpuset", &types.LinuxContainerResources{CpusetCpus: "0"}, &rspec.LinuxResources{CPU: &rspec.LinuxCPU{Cpus: "0"}}, false},
+		{"conversion dropped memory", &types.LinuxContainerResources{MemoryLimitInBytes: limit}, nil, true},
+		{"conversion dropped shares", &types.LinuxContainerResources{CpuShares: shares}, nil, true},
+		{"NRI memory", nil, &rspec.LinuxResources{Memory: &rspec.LinuxMemory{Limit: &limit}}, true},
+		{"NRI quota", nil, &rspec.LinuxResources{CPU: &rspec.LinuxCPU{Quota: &quota}}, true},
+		{"NRI period", nil, &rspec.LinuxResources{CPU: &rspec.LinuxCPU{Period: &period}}, true},
+		{"NRI shares", nil, &rspec.LinuxResources{CPU: &rspec.LinuxCPU{Shares: &shares}}, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			g := &generate.Generator{Config: &rspec.Spec{Annotations: map[string]string{"io.5bsd.resources.rss.max": "invalid", "unrelated": "keep"}, Linux: &rspec.Linux{Resources: tc.oci}}}
+			c := &types.ContainerConfig{Linux: &types.LinuxContainerConfig{Resources: tc.cri}}
+			before, _ := json.Marshal(g.Config)
+			err := applyPlatformResourceLimits(g, c)
+			if (err != nil) != tc.bad {
+				t.Fatalf("got %v", err)
+			}
+			after, _ := json.Marshal(g.Config)
+			if tc.bad && string(before) != string(after) {
+				t.Fatal("failed validation mutated spec")
+			}
+			if !tc.bad && (g.Config.Annotations["io.5bsd.resources.rss.max"] != "" || g.Config.Annotations["unrelated"] != "keep") {
+				t.Fatal("incorrect annotation policy")
+			}
+		})
+	}
+}
