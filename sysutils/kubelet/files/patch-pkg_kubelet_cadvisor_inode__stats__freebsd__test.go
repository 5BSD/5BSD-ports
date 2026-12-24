--- pkg/kubelet/cadvisor/inode_stats_freebsd_test.go.orig
+++ pkg/kubelet/cadvisor/inode_stats_freebsd_test.go
@@ -0,0 +1,70 @@
+//go:build freebsd
+
+package cadvisor
+
+import (
+	"math"
+	"testing"
+	"time"
+
+	"golang.org/x/sys/unix"
+)
+
+func TestFreeBSDInodeAccounting(t *testing.T) {
+	tests := []struct {
+		name  string
+		files uint64
+		free  int64
+		known bool
+	}{
+		{name: "valid capacity", files: 100, free: 25, known: true},
+		{name: "full filesystem", files: 100, free: 0, known: true},
+		{name: "all free", files: 100, free: 100, known: true},
+		{name: "largest usable capacity", files: math.MaxInt64, free: math.MaxInt64, known: true},
+		{name: "capacity over int64", files: uint64(math.MaxInt64) + 1, free: 1},
+		{name: "maximum uint64 capacity", files: math.MaxUint64, free: math.MaxInt64},
+		{name: "not reported", files: 0, free: 0},
+		{name: "negative free", files: 100, free: -1},
+		{name: "free exceeds total", files: 100, free: 101},
+	}
+	for _, tt := range tests {
+		t.Run(tt.name, func(t *testing.T) {
+			st := unix.Statfs_t{Blocks: 100, Bfree: 25, Bavail: 20, Bsize: 4096, Files: tt.files, Ffree: tt.free}
+			info, err := fsInfoFromStatfs(&st, time.Unix(1700000000, 0))
+			if err != nil {
+				t.Fatal(err)
+			}
+			if info.Capacity != 409600 || info.Available != 81920 || info.Usage != 307200 {
+				t.Fatalf("byte accounting changed: %+v", info)
+			}
+			if (info.Inodes != nil) != tt.known || (info.InodesFree != nil) != tt.known {
+				t.Fatalf("known=%v, total=%v, free=%v", tt.known, info.Inodes, info.InodesFree)
+			}
+			if tt.known && (*info.Inodes != tt.files || *info.InodesFree != uint64(tt.free)) {
+				t.Fatalf("counts = %d/%d", *info.Inodes, *info.InodesFree)
+			}
+		})
+	}
+}
+
+func TestFreeBSDInodeLiveStatfs(t *testing.T) {
+	var st unix.Statfs_t
+	if err := unix.Statfs(t.TempDir(), &st); err != nil {
+		t.Fatal(err)
+	}
+	info, err := fsInfoFromStatfs(&st, time.Now())
+	if err != nil {
+		t.Fatal(err)
+	}
+	t.Logf("filesystem=%q files=%d free=%d", toString(st.Fstypename[:]), st.Files, st.Ffree)
+	valid := st.Files > 0 && st.Files <= math.MaxInt64 && st.Ffree >= 0 && uint64(st.Ffree) <= st.Files
+	if !valid {
+		if info.Inodes != nil || info.InodesFree != nil {
+			t.Fatal("invalid live counts were reported")
+		}
+		t.Skip("filesystem did not provide usable inode counts")
+	}
+	if info.Inodes == nil || info.InodesFree == nil || *info.Inodes != st.Files || *info.InodesFree != uint64(st.Ffree) {
+		t.Fatalf("live counts differ from statfs: %+v", info)
+	}
+}
