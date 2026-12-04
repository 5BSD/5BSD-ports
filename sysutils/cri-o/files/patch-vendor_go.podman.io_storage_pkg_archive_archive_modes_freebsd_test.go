--- /dev/null
+++ vendor/go.podman.io/storage/pkg/archive/archive_modes_freebsd_test.go
@@ -0,0 +1,62 @@
+//go:build freebsd
+
+package archive
+
+import (
+	"archive/tar"
+	"os"
+	"path/filepath"
+	"testing"
+)
+
+func TestBSDArchiveSpecialModes(t *testing.T) {
+	for _, tc := range []struct {
+		name string
+		mode int64
+		dir  bool
+	}{
+		{"ordinary", 0755, false}, {"setuid", 04755, false},
+		{"setgid", 02755, false}, {"both", 06755, false},
+		{"sticky-directory", 01777, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			path := filepath.Join(t.TempDir(), "entry")
+			var err error
+			if tc.dir {
+				err = os.Mkdir(path, 0700)
+			} else {
+				err = os.WriteFile(path, nil, 0600)
+			}
+			if err != nil {
+				t.Fatal(err)
+			}
+			hdr := &tar.Header{Name: "entry", Mode: tc.mode, Typeflag: tar.TypeReg}
+			if tc.dir {
+				hdr.Typeflag = tar.TypeDir
+			}
+			if err := handleLChmod(hdr, path, hdr.FileInfo(), nil); err != nil {
+				t.Fatal(err)
+			}
+			got, err := os.Stat(path)
+			if err != nil {
+				t.Fatal(err)
+			}
+			want := hdr.FileInfo().Mode()
+			mask := os.ModePerm | os.ModeSetuid | os.ModeSetgid | os.ModeSticky
+			if got.Mode()&mask != want&mask {
+				t.Fatalf("mode got %v want %v", got.Mode(), want)
+			}
+			forced := os.FileMode(0700)
+			if err := handleLChmod(hdr, path, hdr.FileInfo(), &forced); err != nil {
+				t.Fatal(err)
+			}
+			got, err = os.Stat(path)
+			if err != nil {
+				t.Fatal(err)
+			}
+			if got.Mode()&mask != forced {
+				t.Fatalf("force mask got %v want %v", got.Mode(), forced)
+			}
+		})
+	}
+}
