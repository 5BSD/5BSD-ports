--- server/image_fs_info.go.orig
+++ server/image_fs_info.go
@@ -12,7 +12,7 @@
 	crioStorage "github.com/cri-o/cri-o/utils"
 )
 
-func getStorageFsInfo(store storage.Store) (*types.ImageFsInfoResponse, error) {
+func getStorageFsInfo(ctx context.Context, store storage.Store) (*types.ImageFsInfoResponse, error) {
 	rootPath := store.GraphRoot()
 	imagePath := store.ImageStore()
 	storageDriver := store.GraphDriverName()
@@ -25,7 +25,7 @@
 		graphRootPath = path.Join(rootPath, storageDriver+"-containers")
 	}
 
-	graphUsage, err := getUsage(graphRootPath)
+	graphUsage, err := getUsage(ctx, graphRootPath)
 	if err != nil {
 		return nil, fmt.Errorf("unable to get usage for %s: %w", graphRootPath, err)
 	}
@@ -43,7 +43,7 @@
 
 	imageRoot := path.Join(imagePath, storageDriver+"-images")
 
-	imageUsage, err := getUsage(imageRoot)
+	imageUsage, err := getUsage(ctx, imageRoot)
 	if err != nil {
 		return nil, fmt.Errorf("unable to get usage for %s: %w", imageRoot, err)
 	}
@@ -54,10 +54,10 @@
 }
 
 // ImageFsInfo returns information of the filesystem that is used to store images.
-func (s *Server) ImageFsInfo(context.Context, *types.ImageFsInfoRequest) (*types.ImageFsInfoResponse, error) {
+func (s *Server) ImageFsInfo(ctx context.Context, _ *types.ImageFsInfoRequest) (*types.ImageFsInfoResponse, error) {
 	store := s.ContainerServer.StorageImageServer().GetStore()
 
-	fsUsage, err := getStorageFsInfo(store)
+	fsUsage, err := getStorageFsInfo(ctx, store)
 	if err != nil {
 		return nil, fmt.Errorf("get image fs info %w", err)
 	}
@@ -65,8 +65,8 @@
 	return fsUsage, nil
 }
 
-func getUsage(containerPath string) (*types.FilesystemUsage, error) {
-	bytes, inodes, err := crioStorage.GetDiskUsageStats(containerPath)
+func getUsage(ctx context.Context, containerPath string) (*types.FilesystemUsage, error) {
+	bytes, inodes, err := crioStorage.GetDiskUsageStatsContext(ctx, containerPath)
 	if err != nil {
 		return nil, fmt.Errorf("get disk usage for path %s: %w", containerPath, err)
 	}
