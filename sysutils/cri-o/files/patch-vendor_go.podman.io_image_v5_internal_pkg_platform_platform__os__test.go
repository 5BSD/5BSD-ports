--- /dev/null
+++ vendor/go.podman.io/image/v5/internal/pkg/platform/platform_os_test.go
@@ -0,0 +1,57 @@
+package platform
+
+import (
+	"reflect"
+	"runtime"
+	"testing"
+
+	imgspecv1 "github.com/opencontainers/image-spec/specs-go/v1"
+	"go.podman.io/image/v5/types"
+)
+
+func TestDefaultOperatingSystemPreference(t *testing.T) {
+	for _, ctx := range []*types.SystemContext{nil, {}} {
+		platforms := WantedPlatforms(ctx)
+		var systems []string
+		for _, p := range platforms {
+			if len(systems) == 0 || systems[len(systems)-1] != p.OS {
+				systems = append(systems, p.OS)
+			}
+		}
+		want := []string{runtime.GOOS}
+		if runtime.GOOS == "freebsd" {
+			want = append(want, "linux")
+		}
+		if !reflect.DeepEqual(systems, want) {
+			t.Fatalf("default OS order: got %v, want %v", systems, want)
+		}
+	}
+}
+
+func TestExplicitOperatingSystemNeverFallsBack(t *testing.T) {
+	for _, os := range []string{"freebsd", "linux", "windows"} {
+		t.Run(os, func(t *testing.T) {
+			platforms := WantedPlatforms(&types.SystemContext{OSChoice: os, ArchitectureChoice: "amd64"})
+			want := []imgspecv1.Platform{{OS: os, Architecture: "amd64"}}
+			if !reflect.DeepEqual(platforms, want) {
+				t.Fatalf("explicit OS: got %+v, want %+v", platforms, want)
+			}
+		})
+	}
+}
+
+func TestNativeVariantsPrecedeLinuxFallback(t *testing.T) {
+	ctx := &types.SystemContext{ArchitectureChoice: "arm64", VariantChoice: "v8"}
+	want := []imgspecv1.Platform{
+		{OS: runtime.GOOS, Architecture: "arm64", Variant: "v8"},
+		{OS: runtime.GOOS, Architecture: "arm64"},
+	}
+	if runtime.GOOS == "freebsd" {
+		want = append(want,
+			imgspecv1.Platform{OS: "linux", Architecture: "arm64", Variant: "v8"},
+			imgspecv1.Platform{OS: "linux", Architecture: "arm64"})
+	}
+	if got := WantedPlatforms(ctx); !reflect.DeepEqual(got, want) {
+		t.Fatalf("variant/OS preference: got %+v, want %+v", got, want)
+	}
+}
