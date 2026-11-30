--- pkg/volume/util/fs/fs_freebsd_test.go.orig
+++ pkg/volume/util/fs/fs_freebsd_test.go
@@ -0,0 +1,100 @@
+//go:build freebsd
+
+package fs
+
+import (
+	"os"
+	"os/exec"
+	"path/filepath"
+	"strconv"
+	"strings"
+	"testing"
+)
+
+// Compare allocated bytes with the system utility instead of duplicating the
+// walker's block arithmetic. The fixture also checks hardlink deduplication,
+// sparse allocation, and that symlink targets outside the volume stay outside.
+func TestFreeBSDDiskUsageMatchesDU(t *testing.T) {
+	root := t.TempDir()
+	outside := t.TempDir()
+	data := make([]byte, 32768)
+	for i := range data {
+		data[i] = byte(i*17 + i/251)
+	}
+	if err := os.WriteFile(filepath.Join(root, "data"), data, 0600); err != nil {
+		t.Fatal(err)
+	}
+	if err := os.WriteFile(filepath.Join(outside, "external"), data, 0600); err != nil {
+		t.Fatal(err)
+	}
+	nested := filepath.Join(root, "nested")
+	if err := os.Mkdir(nested, 0700); err != nil {
+		t.Fatal(err)
+	}
+	if err := os.Link(filepath.Join(root, "data"), filepath.Join(nested, "alias")); err != nil {
+		t.Fatal(err)
+	}
+	if err := os.Symlink(outside, filepath.Join(root, "outside-link")); err != nil {
+		t.Fatal(err)
+	}
+	if err := os.Symlink(filepath.Join(outside, "missing"), filepath.Join(root, "dangling")); err != nil {
+		t.Fatal(err)
+	}
+	sparse, err := os.Create(filepath.Join(root, "sparse"))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if _, err := sparse.WriteAt([]byte{1}, 64*1024*1024); err != nil {
+		sparse.Close()
+		t.Fatal(err)
+	}
+	if err := sparse.Close(); err != nil {
+		t.Fatal(err)
+	}
+	got, err := DiskUsage(root)
+	if err != nil {
+		t.Fatal(err)
+	}
+	// root, nested, data (two names), sparse, and two symlinks.
+	if got.Inodes != 6 {
+		t.Fatalf("got %d inodes, want 6 unique entries without following symlinks", got.Inodes)
+	}
+	output, err := exec.Command("env", "BLOCKSIZE=512", "du", "-s", "-x", root).CombinedOutput()
+	if err != nil {
+		t.Fatalf("du failed: %v: %s", err, output)
+	}
+	fields := strings.Fields(string(output))
+	if len(fields) != 2 {
+		t.Fatalf("unexpected du output: %q", output)
+	}
+	blocks, err := strconv.ParseInt(fields[0], 10, 64)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if got.Bytes != blocks*512 {
+		t.Fatalf("DiskUsage=%d bytes, system du=%d bytes", got.Bytes, blocks*512)
+	}
+	// Altering an external target must not change the volume measurement.
+	if err := os.WriteFile(filepath.Join(outside, "another"), data, 0600); err != nil {
+		t.Fatal(err)
+	}
+	after, err := DiskUsage(root)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if after != got {
+		t.Fatalf("external symlink target affected usage: before=%+v after=%+v", got, after)
+	}
+}
+
+func TestFreeBSDDiskUsageMissingPaths(t *testing.T) {
+	missing := filepath.Join(t.TempDir(), "missing")
+	for _, path := range []string{"", missing} {
+		if _, err := DiskUsage(path); err == nil {
+			t.Errorf("DiskUsage(%q) succeeded", path)
+		}
+		if _, _, _, _, _, _, err := Info(path); err == nil {
+			t.Errorf("Info(%q) succeeded", path)
+		}
+	}
+}
