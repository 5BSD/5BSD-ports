--- /dev/null
+++ staging/src/k8s.io/component-base/metrics/processstarttime_freebsd_test.go
@@ -0,0 +1,31 @@
+//go:build freebsd && cgo
+
+package metrics
+
+import (
+	"testing"
+	"time"
+)
+
+var nativeTestInitialized = time.Now()
+
+func TestFreeBSDProcessStart(t *testing.T) {
+	// A registration-time approximation would be later than package init.
+	time.Sleep(200 * time.Millisecond)
+	first, err := GetProcessStart()
+	if err != nil {
+		t.Fatal(err)
+	}
+	initialized := float64(nativeTestInitialized.UnixMicro()) / 1e6
+	if first <= 0 || first > initialized {
+		t.Fatalf("kernel start %f must precede test initialization %f", first, initialized)
+	}
+	time.Sleep(200 * time.Millisecond)
+	second, err := GetProcessStart()
+	if err != nil {
+		t.Fatal(err)
+	}
+	if first != second {
+		t.Fatalf("process start changed: %f -> %f", first, second)
+	}
+}
