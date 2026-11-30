--- utils/filesystem.go.orig
+++ utils/filesystem.go
@@ -1,6 +1,7 @@
 package utils
 
 import (
+	"context"
 	"os"
 	"path/filepath"
 	"syscall"
@@ -9,7 +10,22 @@
 // GetDiskUsageStats accepts a path to a directory or file
 // and returns the number of bytes and inodes used by the path.
 func GetDiskUsageStats(path string) (dirSize, inodeCount uint64, _ error) {
-	if err := filepath.Walk(path, func(path string, info os.FileInfo, err error) error {
+	return diskUsageWithWalk(context.Background(), path, filepath.Walk)
+}
+
+// GetDiskUsageStatsContext stops between filesystem operations when ctx is canceled.
+// An in-progress filesystem syscall may not be interruptible.
+func GetDiskUsageStatsContext(ctx context.Context, path string) (uint64, uint64, error) {
+	return diskUsageWithWalk(ctx, path, filepath.Walk)
+}
+func diskUsageWithWalk(ctx context.Context, path string, walk func(string, filepath.WalkFunc) error) (dirSize, inodeCount uint64, _ error) {
+	if err := ctx.Err(); err != nil {
+		return 0, 0, err
+	}
+	if err := walk(path, func(path string, info os.FileInfo, err error) error {
+		if ctxErr := ctx.Err(); ctxErr != nil {
+			return ctxErr
+		}
 		// Walk does not follow symbolic links
 		if err != nil {
 			return err
@@ -23,6 +39,9 @@
 		return 0, 0, err
 	}
 
+	if err := ctx.Err(); err != nil {
+		return 0, 0, err
+	}
 	return dirSize, inodeCount, nil
 }
 
