--- vendor/go.podman.io/storage/pkg/archive/archive_bsd.go.orig
+++ vendor/go.podman.io/storage/pkg/archive/archive_bsd.go
@@ -14,5 +14,16 @@
 	if forceMask != nil {
 		permissionsMask = *forceMask
 	}
-	return unix.Fchmodat(unix.AT_FDCWD, path, uint32(permissionsMask), unix.AT_SYMLINK_NOFOLLOW)
+	// os.FileMode special bits are not the native chmod mode bits.
+	mode := uint32(permissionsMask.Perm())
+	if permissionsMask&os.ModeSetuid != 0 {
+		mode |= unix.S_ISUID
+	}
+	if permissionsMask&os.ModeSetgid != 0 {
+		mode |= unix.S_ISGID
+	}
+	if permissionsMask&os.ModeSticky != 0 {
+		mode |= unix.S_ISVTX
+	}
+	return unix.Fchmodat(unix.AT_FDCWD, path, mode, unix.AT_SYMLINK_NOFOLLOW)
 }
