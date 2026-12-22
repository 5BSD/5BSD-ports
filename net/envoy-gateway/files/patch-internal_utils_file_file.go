--- internal/utils/file/file.go.orig
+++ internal/utils/file/file.go
@@ -13,7 +13,11 @@
 
 // Write writes data into a given filepath.
 func Write(data, filepath string) error {
-	file, err := os.OpenFile(filepath, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
+	return write(data, filepath, 0o644)
+}
+
+func write(data, filepath string, mode os.FileMode) error {
+	file, err := os.OpenFile(filepath, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, mode)
 	if err != nil {
 		return err
 	}
@@ -30,10 +34,17 @@
 
 // WriteDir write data into a given filename under certain directory.
 func WriteDir(data []byte, dir, filename string) error {
-	err := os.MkdirAll(dir, 0o755)
+	err := os.MkdirAll(dir, 0o700)
 	if err != nil {
 		return err
 	}
+	if err := os.Chmod(dir, 0o700); err != nil {
+		return err
+	}
 
-	return Write(string(data), filepath.Join(dir, filename))
+	filePath := filepath.Join(dir, filename)
+	if err := write(string(data), filePath, 0o600); err != nil {
+		return err
+	}
+	return os.Chmod(filePath, 0o600)
 }
