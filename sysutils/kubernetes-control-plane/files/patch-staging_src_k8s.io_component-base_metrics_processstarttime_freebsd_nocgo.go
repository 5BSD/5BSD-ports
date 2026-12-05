--- /dev/null
+++ staging/src/k8s.io/component-base/metrics/processstarttime_freebsd_nocgo.go
@@ -0,0 +1,9 @@
+//go:build freebsd && !cgo
+
+package metrics
+
+import "syscall"
+
+// The maintained native ports enable cgo to use the system's kinfo_proc ABI.
+// Other builds must report the unavailable metric rather than read Linux procfs.
+func GetProcessStart() (float64, error) { return 0, syscall.ENOSYS }
