--- vendor/github.com/envoyproxy/gateway/internal/utils/file/file.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/utils/file/file.go
@@ -6,34 +6,111 @@
 package file
 
 import (
-	"bufio"
+	"errors"
 	"os"
 	"path/filepath"
 )
 
-// Write writes data into a given filepath.
+// privateDirMode is the mode of a directory that holds private keys and
+// secrets: only its owner can enter it.
+const privateDirMode os.FileMode = 0o700
+
+// Write writes data that is not secret into a given filepath.  Private keys
+// and secrets go through WritePrivate or WriteDir.
 func Write(data, filepath string) error {
 	file, err := os.OpenFile(filepath, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
 	if err != nil {
 		return err
 	}
-	defer file.Close()
-	write := bufio.NewWriter(file)
-	_, err = write.WriteString(data)
+	if _, err := file.WriteString(data); err != nil {
+		return errors.Join(err, file.Close())
+	}
+	return file.Close()
+}
+
+// errSymlink refuses to change the mode of a symbolic link's target: whoever
+// could write the link's directory would choose which file is changed.
+var errSymlink = errors.New("is a symbolic link; refusing to change the mode of its target")
+
+// lstatNoLink returns the file information of path itself and refuses a
+// symbolic link.
+func lstatNoLink(path string) (os.FileInfo, error) {
+	info, err := os.Lstat(path)
 	if err != nil {
+		return nil, err
+	}
+	if info.Mode()&os.ModeSymlink != 0 {
+		return nil, &os.PathError{Op: "chmod", Path: path, Err: errSymlink}
+	}
+	return info, nil
+}
+
+// MkdirPrivate makes dir, and any missing parent, a directory only its owner
+// can enter.  Directories are created with that mode; a directory that
+// already exists with group or other access loses it.  A dir that is a
+// symbolic link is refused.
+func MkdirPrivate(dir string) error {
+	if err := os.MkdirAll(dir, privateDirMode); err != nil {
 		return err
 	}
-	write.Flush()
+	info, err := lstatNoLink(dir)
+	if err != nil {
+		return err
+	}
+	if info.Mode().Perm()&^privateDirMode != 0 {
+		return os.Chmod(dir, privateDirMode)
+	}
+	return nil
+}
 
+// RestrictPrivate takes group and other access away from the existing file or
+// directory path and leaves the owner's access as it is.  It is for what an
+// earlier version created with a wider mode; new files and directories are
+// created private by WritePrivate and MkdirPrivate.  A path that is a symbolic
+// link is refused.
+func RestrictPrivate(path string) error {
+	info, err := lstatNoLink(path)
+	if err != nil {
+		return err
+	}
+	if perm := info.Mode().Perm(); perm&^privateDirMode != 0 {
+		return os.Chmod(path, perm&privateDirMode)
+	}
 	return nil
 }
 
-// WriteDir write data into a given filename under certain directory.
-func WriteDir(data []byte, dir, filename string) error {
-	err := os.MkdirAll(dir, 0o755)
+// WritePrivate stores data in the file path so that no other user can read
+// it at any time.  The data is written to a new file in the same directory,
+// which os.CreateTemp creates exclusively with mode 0600, and that file then
+// replaces path.  A file that existed with a wider mode is never reused, and
+// a failed write leaves path as it was.
+func WritePrivate(data []byte, path string) (err error) {
+	tmp, err := os.CreateTemp(filepath.Dir(path), "."+filepath.Base(path)+".*")
 	if err != nil {
 		return err
 	}
+	defer func() {
+		if err != nil {
+			err = errors.Join(err, os.Remove(tmp.Name()))
+		}
+	}()
+	if _, err = tmp.Write(data); err != nil {
+		return errors.Join(err, tmp.Close())
+	}
+	if err = tmp.Sync(); err != nil {
+		return errors.Join(err, tmp.Close())
+	}
+	if err = tmp.Close(); err != nil {
+		return err
+	}
+	return os.Rename(tmp.Name(), path)
+}
 
-	return Write(string(data), filepath.Join(dir, filename))
+// WriteDir writes private data into a given filename under a directory only
+// the owner can enter, creating the directory if needed.
+func WriteDir(data []byte, dir, filename string) error {
+	if err := MkdirPrivate(dir); err != nil {
+		return err
+	}
+	return WritePrivate(data, filepath.Join(dir, filename))
 }
