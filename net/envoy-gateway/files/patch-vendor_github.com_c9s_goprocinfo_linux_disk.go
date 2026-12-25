--- vendor/github.com/c9s/goprocinfo/linux/disk.go.orig
+++ vendor/github.com/c9s/goprocinfo/linux/disk.go
@@ -21,6 +21,6 @@ func ReadDisk(path string) (*Disk, error) {
 	disk.All = fs.Blocks * uint64(fs.Bsize)
 	disk.Free = fs.Bfree * uint64(fs.Bsize)
 	disk.Used = disk.All - disk.Free
-	disk.FreeInodes = fs.Ffree
+	disk.FreeInodes = uint64(fs.Ffree)
 	return &disk, nil
 }
