--- pkg/volume/testing/testing.go.orig
+++ pkg/volume/testing/testing.go
@@ -1308,13 +1308,22 @@
 		return nil, err
 	}
 	defer os.RemoveAll(tmpDir)
-	out, err := exec.New().Command("nice", "-n", "19", "du", "-x", "-s", "-B", "1", tmpDir).CombinedOutput()
+	args := []string{"-n", "19", "du", "-x", "-s", "-B", "1", tmpDir}
+	if goruntime.GOOS == "freebsd" {
+		// BSD du -B changes allocation granularity, not output units.
+		// Explicit 512-byte output units avoid inherited BLOCKSIZE settings.
+		args = []string{"-n", "19", "env", "BLOCKSIZE=512", "du", "-x", "-s", tmpDir}
+	}
+	out, err := exec.New().Command("nice", args...).CombinedOutput()
 	if err != nil {
 		return nil, fmt.Errorf("failed command 'du' on %s with error %v", tmpDir, err)
 	}
 	used, err := resource.ParseQuantity(strings.Fields(string(out))[0])
 	if err != nil {
 		return nil, fmt.Errorf("failed to parse 'du' output %s due to error %v", out, err)
+	}
+	if goruntime.GOOS == "freebsd" {
+		used.Mul(512)
 	}
 	used.Format = resource.BinarySI
 	return &used, nil
