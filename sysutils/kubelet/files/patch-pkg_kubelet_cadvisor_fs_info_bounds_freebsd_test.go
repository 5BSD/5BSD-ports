--- pkg/kubelet/cadvisor/fs_info_bounds_freebsd_test.go.orig
+++ pkg/kubelet/cadvisor/fs_info_bounds_freebsd_test.go
@@ -0,0 +1,50 @@
+//go:build freebsd
+
+package cadvisor
+
+import (
+	"golang.org/x/sys/unix"
+	"math"
+	"testing"
+	"time"
+)
+
+func TestFreeBSDFilesystemAccounting(t *testing.T) {
+	sample := time.Unix(1700000000, 123)
+	tests := []struct {
+		name                                   string
+		blocks, free, size                     uint64
+		available                              int64
+		wantCapacity, wantAvailable, wantUsage uint64
+		fail                                   bool
+	}{
+		{name: "reserved blocks", blocks: 100, free: 30, size: 4096, available: 20, wantCapacity: 409600, wantAvailable: 81920, wantUsage: 286720},
+		{name: "negative availability", blocks: 100, free: 4, size: 4096, available: -2, wantCapacity: 409600, wantAvailable: 0, wantUsage: 393216},
+		{name: "zero available", blocks: 100, free: 3, size: 512, available: 0, wantCapacity: 51200, wantUsage: 49664},
+		{name: "empty filesystem", blocks: 0, free: 0, size: 512},
+		{name: "free exceeds total", blocks: 1, free: 2, size: 512, fail: true},
+		{name: "available exceeds free", blocks: 10, free: 2, size: 512, available: 3, wantCapacity: 5120, wantAvailable: 1536, wantUsage: 4096},
+		{name: "available exceeds capacity", blocks: 10, free: 2, size: 512, available: 11, fail: true},
+		{name: "zero block size", blocks: 1, size: 0, fail: true},
+		{name: "multiply overflow", blocks: math.MaxUint64, free: 1, size: 2, fail: true},
+		{name: "largest exact capacity", blocks: math.MaxUint64, free: 1, size: 1, wantCapacity: math.MaxUint64, wantUsage: math.MaxUint64 - 1},
+	}
+	for _, tc := range tests {
+		t.Run(tc.name, func(t *testing.T) {
+			st := unix.Statfs_t{Blocks: tc.blocks, Bfree: tc.free, Bavail: tc.available, Bsize: tc.size}
+			got, err := fsInfoFromStatfs(&st, sample)
+			if tc.fail {
+				if err == nil {
+					t.Fatal("expected failure")
+				}
+				return
+			}
+			if err != nil {
+				t.Fatal(err)
+			}
+			if got.Capacity != tc.wantCapacity || got.Available != tc.wantAvailable || got.Usage != tc.wantUsage || !got.Timestamp.Equal(sample) {
+				t.Fatalf("unexpected FsInfo: %+v", got)
+			}
+		})
+	}
+}
