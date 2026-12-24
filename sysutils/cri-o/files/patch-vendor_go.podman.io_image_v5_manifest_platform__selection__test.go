--- /dev/null
+++ vendor/go.podman.io/image/v5/manifest/platform_selection_test.go
@@ -0,0 +1,66 @@
+package manifest_test
+
+import (
+	"encoding/json"
+	"runtime"
+	"strings"
+	"testing"
+
+	"go.podman.io/image/v5/manifest"
+	"go.podman.io/image/v5/types"
+)
+
+func TestFreeBSDAndLinuxManifestSelection(t *testing.T) {
+	if runtime.GOOS != "freebsd" && runtime.GOOS != "linux" {
+		t.Skip("runtime selection matrix covers FreeBSD and Linux")
+	}
+	nativeDigest := "sha256:" + strings.Repeat("1", 64)
+	linuxDigest := "sha256:" + strings.Repeat("2", 64)
+	descriptor := func(os, arch, digest string) map[string]any {
+		return map[string]any{"mediaType": "application/vnd.oci.image.manifest.v1+json",
+			"size": 100, "digest": digest, "platform": map[string]string{"os": os, "architecture": arch}}
+	}
+	native := descriptor("freebsd", "amd64", nativeDigest)
+	linux := descriptor("linux", "amd64", linuxDigest)
+	wantedDefault := linuxDigest
+	if runtime.GOOS == "freebsd" {
+		wantedDefault = nativeDigest
+	}
+	cases := []struct {
+		name    string
+		entries []map[string]any
+		os      string
+		want    string
+	}{
+		{"default prefers native regardless of index order", []map[string]any{linux, native}, "", wantedDefault},
+		{"linux-only index works by default", []map[string]any{linux}, "", linuxDigest},
+		{"explicit native rejects linux-only index", []map[string]any{linux}, "freebsd", ""},
+		{"explicit linux selects linux", []map[string]any{native, linux}, "linux", linuxDigest},
+		{"explicit native selects native", []map[string]any{linux, native}, "freebsd", nativeDigest},
+		{"explicit unsupported OS fails", []map[string]any{linux, native}, "windows", ""},
+		{"wrong architecture is not a fallback", []map[string]any{descriptor("linux", "arm64", linuxDigest)}, "", ""},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			blob, err := json.Marshal(map[string]any{"schemaVersion": 2,
+				"mediaType": "application/vnd.oci.image.index.v1+json", "manifests": tc.entries})
+			if err != nil {
+				t.Fatal(err)
+			}
+			list, err := manifest.ListFromBlob(blob, "application/vnd.oci.image.index.v1+json")
+			if err != nil {
+				t.Fatal(err)
+			}
+			got, err := list.ChooseInstance(&types.SystemContext{OSChoice: tc.os, ArchitectureChoice: "amd64"})
+			if tc.want == "" {
+				if err == nil {
+					t.Fatalf("unexpected selection %s", got)
+				}
+				return
+			}
+			if err != nil || got.String() != tc.want {
+				t.Fatalf("manifest selection: got %s, error %v, want %s", got, err, tc.want)
+			}
+		})
+	}
+}
