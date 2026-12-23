--- /dev/null
+++ server/container_rss_freebsd_test.go
@@ -0,0 +1,47 @@
+package server
+
+import (
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+	"github.com/opencontainers/runtime-tools/generate"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"strings"
+	"testing"
+)
+
+func Test5BSDMemoryResourcesPreserveStandardOCIAndClearLegacyRSS(t *testing.T) {
+	const key = "io.5bsd.resources.rss.max"
+	for _, tc := range []struct {
+		name     string
+		limit    int64
+		supplied string
+		want     string
+		wantErr  string
+		bad      bool
+	}{
+		{"positive limit is preserved by preflight-gated path", 67108864, "1073741824", "", "", false},
+		{"maximum positive limit is not translated to RSS", 9223372036854775807, "1", "", "", false},
+		{"unlimited clears injected annotation", 0, "67108864", "", "", false},
+		{"negative rejected", -1, "67108864", "", "negative", true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			g := &generate.Generator{Config: &rspec.Spec{Annotations: map[string]string{key: tc.supplied, "unrelated": "keep"}}}
+			c := &types.ContainerConfig{Linux: &types.LinuxContainerConfig{Resources: &types.LinuxContainerResources{MemoryLimitInBytes: tc.limit}}}
+			err := applyPlatformResourceLimits(g, c)
+			if (err != nil) != tc.bad || (tc.wantErr != "" && (err == nil || !strings.Contains(err.Error(), tc.wantErr))) {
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
