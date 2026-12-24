--- /dev/null
+++ internal/storage/deletelayer_alias_freebsd_test.go
@@ -0,0 +1,39 @@
+//go:build freebsd
+
+package storage_test
+
+import (
+	"errors"
+	cs "go.podman.io/storage"
+	"go.podman.io/storage/pkg/idtools"
+	cstypes "go.podman.io/storage/types"
+	"os"
+	"path/filepath"
+	"testing"
+)
+
+func TestImageLayerAliasCannotBeDeleted(t *testing.T) {
+	dir := t.TempDir()
+	backend, err := cs.GetStore(cstypes.StoreOptions{RunRoot: filepath.Join(dir, "run"), GraphRoot: filepath.Join(dir, "graph"), GraphDriverName: "vfs", UIDMap: []idtools.IDMap{{ContainerID: 0, HostID: os.Getuid(), Size: 1}}, GIDMap: []idtools.IDMap{{ContainerID: 0, HostID: os.Getgid(), Size: 1}}})
+	if err != nil {
+		t.Fatal(err)
+	}
+	defer backend.Shutdown(false)
+	layer, err := backend.CreateLayer("", "", []string{"image-layer-alias"}, "", true, nil)
+	if err != nil {
+		t.Fatal(err)
+	}
+	image, err := backend.CreateImage("", nil, layer.ID, "", nil)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err := backend.DeleteLayer("image-layer-alias"); !errors.Is(err, cs.ErrLayerUsedByImage) {
+		t.Fatalf("got %v, want ErrLayerUsedByImage", err)
+	}
+	if _, err := backend.Layer(layer.ID); err != nil {
+		t.Fatal(err)
+	}
+	if _, err := backend.Image(image.ID); err != nil {
+		t.Fatal(err)
+	}
+}
