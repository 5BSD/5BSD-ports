--- /dev/null
+++ server/container_image_mounts_freebsd_test.go
@@ -0,0 +1,73 @@
+package server
+
+import (
+	"context"
+	"slices"
+	"testing"
+
+	ctrfactory "github.com/cri-o/cri-o/internal/factory/container"
+	"github.com/cri-o/cri-o/internal/storage"
+	v1 "github.com/opencontainers/image-spec/specs-go/v1"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+func TestFreeBSDImageFilesystemMounts(t *testing.T) {
+	for _, imageOS := range []string{"linux", "freebsd", "", "windows"} {
+		for _, override := range []bool{false, true} {
+			t.Run(imageOS+map[bool]string{true: "/override", false: "/default"}[override], func(t *testing.T) {
+				ctr, err := ctrfactory.New()
+				if err != nil {
+					t.Fatal(err)
+				}
+				cfg := &types.ContainerConfig{Metadata: &types.ContainerMetadata{Name: "mount-test"}}
+				if override {
+					for _, dst := range []string{"/proc", "/sys"} {
+						cfg.Mounts = append(cfg.Mounts, &types.Mount{ContainerPath: dst, HostPath: t.TempDir(), Readonly: true})
+					}
+				}
+				if err := ctr.SetConfig(cfg, &types.PodSandboxConfig{}); err != nil {
+					t.Fatal(err)
+				}
+				info := &storage.ContainerInfo{Config: &v1.Image{Platform: v1.Platform{OS: imageOS}}}
+				_, binds, _, err := (&Server{}).addOCIBindMounts(context.Background(), ctr, info, false, false, false, false, false)
+				if err != nil {
+					t.Fatal(err)
+				}
+				found := map[string]string{}
+				for _, mount := range append(ctr.Spec().Mounts(), binds...) {
+					if mount.Destination != "/proc" && mount.Destination != "/sys" {
+						continue
+					}
+					if _, exists := found[mount.Destination]; exists {
+						t.Fatalf("duplicate mount: %s", mount.Destination)
+					}
+					found[mount.Destination] = mount.Type
+				}
+				for dst, kind := range map[string]string{"/proc": "linprocfs", "/sys": "linsysfs"} {
+					want := ""
+					if imageOS == "linux" {
+						want = kind
+					}
+					if override {
+						want = ""
+						present := false
+						for _, mount := range binds {
+							if mount.Destination == dst {
+								present = true
+								if mount.Source == "" || !slices.Contains(mount.Options, "ro") {
+									t.Fatalf("override lost source or readonly: %+v", mount)
+								}
+							}
+						}
+						if !present {
+							t.Fatalf("missing explicit mount at %s", dst)
+						}
+					}
+					if found[dst] != want {
+						t.Errorf("%s type=%q want=%q", dst, found[dst], want)
+					}
+				}
+			})
+		}
+	}
+}
