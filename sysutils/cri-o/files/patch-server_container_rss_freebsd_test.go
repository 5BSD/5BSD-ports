--- /dev/null
+++ server/container_rss_freebsd_test.go
@@ -0,0 +1,46 @@
+package server
+
+import (
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"testing"
+)
+
+func Test5BSDRSSResourceAnnotation(t *testing.T) {
+	const key = "io.5bsd.resources.rss.max"
+	for _, tc := range []struct {
+		name     string
+		limit    int64
+		supplied string
+		want     string
+		bad      bool
+	}{
+		{"limit overrides weaker annotation", 67108864, "1073741824", "67108864", false},
+		{"limit overrides malformed annotation", 67108864, "invalid", "67108864", false},
+		{"unlimited clears injected annotation", 0, "67108864", "", false},
+		{"negative rejected", -1, "67108864", "", true},
+		{"int64 preserved", 9223372036854775807, "1", "9223372036854775807", false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			g := &generate.Generator{Config: &rspec.Spec{Annotations: map[string]string{key: tc.supplied, "unrelated": "keep"}}}
+			c := &types.ContainerConfig{Linux: &types.LinuxContainerConfig{Resources: &types.LinuxContainerResources{MemoryLimitInBytes: tc.limit}}}
+			err := applyPlatformResourceLimits(g, c)
+			if (err != nil) != tc.bad {
+				t.Fatalf("error %v", err)
+			}
+			if g.Config.Annotations[key] != tc.want || g.Config.Annotations["unrelated"] != "keep" {
+				t.Fatalf("annotations %v", g.Config.Annotations)
+			}
+		})
+	}
+	for _, c := range []*types.ContainerConfig{nil, {}, {Linux: &types.LinuxContainerConfig{}}} {
+		g := &generate.Generator{Config: &rspec.Spec{}}
+		if err := applyPlatformResourceLimits(g, c); err != nil {
+			t.Fatal(err)
+		}
+		if _, ok := g.Config.Annotations[key]; ok {
+			t.Fatal("unexpected limit")
+		}
+	}
+}
