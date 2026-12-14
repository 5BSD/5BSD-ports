--- /dev/null
+++ internal/oci/rdom_sweep_freebsd_test.go
@@ -0,0 +1,21 @@
+package oci
+
+import (
+	"reflect"
+	"testing"
+)
+
+func TestRDOMSweepArgs(t *testing.T) {
+	got := rdomSweepArgs("/var/run/ocijail", []string{"aaa", "bbb"})
+	want := []string{"--root", "/var/run/ocijail", "rdom", "sweep", "--keep", "aaa", "--keep", "bbb"}
+	if !reflect.DeepEqual(got, want) {
+		t.Fatalf("%v, want %v", got, want)
+	}
+	// No sandbox at all is a sweep that keeps nothing, not a sweep of everything
+	// but a malformed command line.
+	got = rdomSweepArgs("/r", nil)
+	want = []string{"--root", "/r", "rdom", "sweep"}
+	if !reflect.DeepEqual(got, want) {
+		t.Fatalf("%v, want %v", got, want)
+	}
+}
