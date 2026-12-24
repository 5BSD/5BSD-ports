--- server/container_create_linux.go.orig
+++ server/container_create_linux.go
@@ -15,7 +15,6 @@
 	"github.com/intel/goresctrl/pkg/blockio"
 	rspec "github.com/opencontainers/runtime-spec/specs-go"
 	"github.com/opencontainers/runtime-tools/generate"
-	libartTypes "go.podman.io/common/pkg/libartifact/types"
 	"go.podman.io/storage/pkg/idtools"
 	"go.podman.io/storage/pkg/mount"
 	"golang.org/x/sys/unix"
@@ -476,34 +475,6 @@
 	}
 
 	return volumes, nil
-}
-
-func FilterMountPathsBySubPath(ctx context.Context, artifact, subPath string, paths []libartTypes.BlobMountPath) (filteredPaths []libartTypes.BlobMountPath, err error) {
-	if subPath == "" || subPath == "." {
-		return paths, nil
-	}
-
-	cleanSubPath := filepath.Clean(subPath) + "/"
-
-	if !slices.ContainsFunc(paths, func(val libartTypes.BlobMountPath) bool {
-		return strings.HasPrefix(val.Name, cleanSubPath)
-	}) {
-		return nil, fmt.Errorf("%w: sub path %q does not exist in OCI artifact volume %q", crierrors.ErrImageVolumeMountFailed, subPath, artifact)
-	}
-
-	for _, path := range paths {
-		if !strings.HasPrefix(path.Name, cleanSubPath) {
-			log.Debugf(ctx, "Skipping to mount artifact path %q because it's not a sub path of %q", path.Name, subPath)
-
-			continue
-		}
-
-		newPath := strings.TrimPrefix(path.Name, cleanSubPath)
-		log.Debugf(ctx, "Modifying artifact mount path from %q to %q because of user specified sub path %q", path.Name, newPath, cleanSubPath)
-		filteredPaths = append(filteredPaths, libartTypes.BlobMountPath{Name: newPath, SourcePath: path.SourcePath})
-	}
-
-	return filteredPaths, nil
 }
 
 // mountImage adds required image mounts to the provided spec generator and returns a corresponding ContainerVolume.
