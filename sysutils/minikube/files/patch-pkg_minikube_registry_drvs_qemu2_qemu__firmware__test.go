--- /dev/null
+++ pkg/minikube/registry/drvs/qemu2/qemu_firmware_test.go
@@ -0,0 +1,89 @@
+package qemu2
+
+import (
+	"github.com/spf13/viper"
+	"os"
+	"path/filepath"
+	"runtime"
+	"testing"
+)
+
+func TestQEMUFirmwareCustomPath(t *testing.T) {
+	for _, custom := range []string{"/private/custom.fd", "relative.fd", "/firmware with spaces/custom.fd"} {
+		got, err := qemuFirmwarePath(custom)
+		if err != nil || got != custom {
+			t.Fatalf("custom override lost: %q %v", got, err)
+		}
+	}
+}
+
+func TestFreeBSDFirmwareArchitectures(t *testing.T) {
+	original := freeBSDQEMUShare
+	t.Cleanup(func() { freeBSDQEMUShare = original })
+	for _, prefix := range []string{"/usr/local/share/qemu", "/opt/ports/share/qemu"} {
+		freeBSDQEMUShare = prefix
+		for arch, file := range map[string]string{"amd64": "edk2-x86_64-code.fd", "arm64": "edk2-aarch64-code.fd"} {
+			got, err := freeBSDFirmwarePath(arch)
+			if err != nil || got != filepath.Join(prefix, file) {
+				t.Fatalf("%s %s: %q %v", prefix, arch, got, err)
+			}
+		}
+		if got, err := freeBSDFirmwarePath("unknown"); err == nil || got != "" {
+			t.Fatalf("unknown arch accepted: %q %v", got, err)
+		}
+	}
+}
+
+func TestQEMUFirmwareNativeDefault(t *testing.T) {
+	got, err := qemuFirmwarePath("")
+	if runtime.GOOS == "freebsd" {
+		expected, wantErr := freeBSDFirmwarePath(runtime.GOARCH)
+		if got != expected || (err != nil) != (wantErr != nil) {
+			t.Fatalf("native default: %q %v want %q %v", got, err, expected, wantErr)
+		}
+	}
+}
+
+func TestQEMUFirmwareStatus(t *testing.T) {
+	if runtime.GOOS != "freebsd" {
+		t.Skip("FreeBSD port integration")
+	}
+	dir := t.TempDir()
+	program, err := qemuSystemProgram()
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err := os.WriteFile(filepath.Join(dir, program), []byte("#!/bin/sh\nexit 0\n"), 0700); err != nil {
+		t.Fatal(err)
+	}
+	t.Setenv("PATH", dir)
+	original := freeBSDQEMUShare
+	freeBSDQEMUShare = dir
+	previous := viper.GetString("qemu-firmware-path")
+	t.Cleanup(func() { freeBSDQEMUShare = original; viper.Set("qemu-firmware-path", previous) })
+	viper.Set("qemu-firmware-path", "")
+	if got := status(); got.Error == nil {
+		t.Fatal("missing default firmware accepted")
+	}
+	firmware, err := freeBSDFirmwarePath(runtime.GOARCH)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err := os.WriteFile(firmware, []byte("fixture"), 0600); err != nil {
+		t.Fatal(err)
+	}
+	if got := status(); got.Error != nil || !got.Installed || !got.Healthy {
+		t.Fatalf("ports firmware rejected: %+v", got)
+	}
+	custom := filepath.Join(dir, "custom.fd")
+	viper.Set("qemu-firmware-path", custom)
+	if got := status(); got.Error == nil {
+		t.Fatal("missing custom firmware fell back to default")
+	}
+	if err := os.WriteFile(custom, []byte("fixture"), 0600); err != nil {
+		t.Fatal(err)
+	}
+	if got := status(); got.Error != nil || !got.Healthy {
+		t.Fatalf("custom firmware rejected: %+v", got)
+	}
+}
