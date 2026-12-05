--- /dev/null
+++ utils/imagefs_cancel_test.go
@@ -0,0 +1,52 @@
+package utils
+
+import (
+	"context"
+	"errors"
+	"os"
+	"path/filepath"
+	"testing"
+)
+
+func TestDiskUsageCancellation(t *testing.T) {
+	dir := t.TempDir()
+	if e := os.WriteFile(filepath.Join(dir, "one"), []byte("data"), 0600); e != nil {
+		t.Fatal(e)
+	}
+	t.Run("already-canceled", func(t *testing.T) {
+		ctx, cancel := context.WithCancel(context.Background())
+		cancel()
+		b, n, e := GetDiskUsageStatsContext(ctx, dir)
+		if !errors.Is(e, context.Canceled) || b != 0 || n != 0 {
+			t.Fatalf("%d %d %v", b, n, e)
+		}
+	})
+	t.Run("mid-walk", func(t *testing.T) {
+		ctx, cancel := context.WithCancel(context.Background())
+		defer cancel()
+		info, e := os.Stat(dir)
+		if e != nil {
+			t.Fatal(e)
+		}
+		calls := 0
+		walk := func(path string, fn filepath.WalkFunc) error {
+			calls++
+			if e := fn(path, info, nil); e != nil {
+				return e
+			}
+			cancel()
+			return fn(filepath.Join(path, "one"), info, nil)
+		}
+		b, n, e := diskUsageWithWalk(ctx, dir, walk)
+		if !errors.Is(e, context.Canceled) || b != 0 || n != 0 || calls != 1 {
+			t.Fatalf("%d %d %v calls=%d", b, n, e, calls)
+		}
+	})
+	t.Run("success", func(t *testing.T) {
+		b, n, e := GetDiskUsageStatsContext(context.Background(), dir)
+		oldB, oldN, oldE := GetDiskUsageStats(dir)
+		if e != nil || oldE != nil || b != oldB || n != oldN || n != 2 {
+			t.Fatalf("%d %d %v vs %d %d %v", b, n, e, oldB, oldN, oldE)
+		}
+	})
+}
