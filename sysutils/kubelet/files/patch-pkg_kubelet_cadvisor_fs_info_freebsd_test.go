--- pkg/kubelet/cadvisor/fs_info_freebsd_test.go.orig
+++ pkg/kubelet/cadvisor/fs_info_freebsd_test.go
@@ -0,0 +1,44 @@
+//go:build freebsd
+
+package cadvisor
+
+import (
+	"golang.org/x/sys/unix"
+	"testing"
+	"time"
+)
+
+func TestFreeBSDFilesystemReservedSpace(t *testing.T) {
+	for _, tc := range []struct {
+		name                    string
+		free                    uint64
+		available               int64
+		wantUsed, wantAvailable uint64
+	}{
+		{"reserved blocks remain free", 30, 20, 70 * 4096, 20 * 4096},
+		{"reserve exhausted", 10, 0, 90 * 4096, 0},
+		{"negative availability", 5, -5, 95 * 4096, 0},
+		{"full filesystem", 0, 0, 100 * 4096, 0},
+		{"empty filesystem", 100, 90, 0, 90 * 4096},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			stat := unix.Statfs_t{Blocks: 100, Bsize: 4096, Bfree: tc.free, Bavail: tc.available}
+			copy(stat.Mntfromname[:], "test-device")
+			copy(stat.Mntonname[:], "/test-mount")
+			sample := time.Unix(1700000000, 0)
+			got, err := fsInfoFromStatfs(&stat, sample)
+			if err != nil {
+				t.Fatal(err)
+			}
+			if !got.Timestamp.Equal(sample) {
+				t.Fatalf("unexpected sample time: %s", got.Timestamp)
+			}
+			if got.Capacity != 409600 || got.Usage != tc.wantUsed || got.Available != tc.wantAvailable {
+				t.Fatalf("capacity/used/available = %d/%d/%d; want %d/%d/%d", got.Capacity, got.Usage, got.Available, 409600, tc.wantUsed, tc.wantAvailable)
+			}
+			if got.Device != "test-device" || got.Mountpoint != "/test-mount" {
+				t.Fatalf("filesystem identity lost: %+v", got)
+			}
+		})
+	}
+}
