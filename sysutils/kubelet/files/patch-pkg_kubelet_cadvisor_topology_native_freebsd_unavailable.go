--- /dev/null
+++ pkg/kubelet/cadvisor/topology_native_freebsd_unavailable.go
@@ -0,0 +1,9 @@
+//go:build freebsd && (!cgo || !amd64)
+
+package cadvisor
+
+import "fmt"
+
+func readFreeBSDTopologySnapshot() (topologySnapshot, error) {
+	return topologySnapshot{}, fmt.Errorf("physical CPU topology requires amd64 with cgo")
+}
