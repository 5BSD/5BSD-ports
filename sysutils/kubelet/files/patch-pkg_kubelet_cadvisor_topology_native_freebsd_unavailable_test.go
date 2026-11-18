--- /dev/null
+++ pkg/kubelet/cadvisor/topology_native_freebsd_unavailable_test.go
@@ -0,0 +1,12 @@
+//go:build freebsd && (!cgo || !amd64)
+
+package cadvisor
+
+import "testing"
+
+func TestFreeBSDTopologyUnavailablePlatform(t *testing.T) {
+	snapshot, err := readFreeBSDTopologySnapshot()
+	if err == nil || snapshot.Count != 0 || snapshot.Physical != nil {
+		t.Fatal("unsupported platform fabricated topology")
+	}
+}
