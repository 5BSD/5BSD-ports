--- /dev/null
+++ server/artifacts.go
@@ -0,0 +1,42 @@
+package server
+
+import (
+	"context"
+	"fmt"
+	"path/filepath"
+	"slices"
+	"strings"
+
+	libartTypes "go.podman.io/common/pkg/libartifact/types"
+	crierrors "k8s.io/cri-api/pkg/errors"
+
+	"github.com/cri-o/cri-o/internal/log"
+)
+
+func FilterMountPathsBySubPath(ctx context.Context, artifact, subPath string, paths []libartTypes.BlobMountPath) (filteredPaths []libartTypes.BlobMountPath, err error) {
+	if subPath == "" || subPath == "." {
+		return paths, nil
+	}
+
+	cleanSubPath := filepath.Clean(subPath) + "/"
+
+	if !slices.ContainsFunc(paths, func(val libartTypes.BlobMountPath) bool {
+		return strings.HasPrefix(val.Name, cleanSubPath)
+	}) {
+		return nil, fmt.Errorf("%w: sub path %q does not exist in OCI artifact volume %q", crierrors.ErrImageVolumeMountFailed, subPath, artifact)
+	}
+
+	for _, path := range paths {
+		if !strings.HasPrefix(path.Name, cleanSubPath) {
+			log.Debugf(ctx, "Skipping to mount artifact path %q because it's not a sub path of %q", path.Name, subPath)
+
+			continue
+		}
+
+		newPath := strings.TrimPrefix(path.Name, cleanSubPath)
+		log.Debugf(ctx, "Modifying artifact mount path from %q to %q because of user specified sub path %q", path.Name, newPath, cleanSubPath)
+		filteredPaths = append(filteredPaths, libartTypes.BlobMountPath{Name: newPath, SourcePath: path.SourcePath})
+	}
+
+	return filteredPaths, nil
+}
