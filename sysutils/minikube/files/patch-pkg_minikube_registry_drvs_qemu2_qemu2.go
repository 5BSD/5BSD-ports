--- pkg/minikube/registry/drvs/qemu2/qemu2.go.orig
+++ pkg/minikube/registry/drvs/qemu2/qemu2.go
@@ -70,9 +70,26 @@
 	}
 }
 
+// Set by the FreeBSD port to honor its configured LOCALBASE.
+var freeBSDQEMUShare = "/usr/local/share/qemu"
+
+func freeBSDFirmwarePath(arch string) (string, error) {
+	switch arch {
+	case "amd64":
+		return filepath.Join(freeBSDQEMUShare, "edk2-x86_64-code.fd"), nil
+	case "arm64":
+		return filepath.Join(freeBSDQEMUShare, "edk2-aarch64-code.fd"), nil
+	default:
+		return "", fmt.Errorf("unknown arch: %s", arch)
+	}
+}
+
 func qemuFirmwarePath(customPath string) (string, error) {
 	if customPath != "" {
 		return customPath, nil
+	}
+	if runtime.GOOS == "freebsd" {
+		return freeBSDFirmwarePath(runtime.GOARCH)
 	}
 	if runtime.GOOS == "windows" {
 		return "C:\\Program Files\\qemu\\share\\edk2-x86_64-code.fd", nil
