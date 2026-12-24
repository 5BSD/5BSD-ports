--- /dev/null
+++ staging/src/k8s.io/component-base/metrics/processstarttime_freebsd.go
@@ -0,0 +1,39 @@
+//go:build freebsd && cgo
+
+package metrics
+
+/*
+#include <sys/types.h>
+#include <sys/sysctl.h>
+#include <sys/user.h>
+#include <errno.h>
+#include <unistd.h>
+
+static int native_process_start(double *start) {
+    struct kinfo_proc info;
+    size_t length = sizeof(info);
+    int pid = getpid();
+    int mib[] = { CTL_KERN, KERN_PROC, KERN_PROC_PID, pid };
+    if (sysctl(mib, 4, &info, &length, NULL, 0) < 0)
+        return errno;
+    if (length != sizeof(info) || info.ki_structsize != sizeof(info) ||
+        info.ki_pid != pid || info.ki_start.tv_sec <= 0 ||
+        info.ki_start.tv_usec < 0 || info.ki_start.tv_usec >= 1000000)
+        return EIO;
+    *start = (double)info.ki_start.tv_sec + (double)info.ki_start.tv_usec / 1000000;
+    return 0;
+}
+*/
+import "C"
+
+import "syscall"
+
+// GetProcessStart reads the kernel's creation time, without Linux procfs or an
+// approximation based on the time at which a collector was registered.
+func GetProcessStart() (float64, error) {
+	var start C.double
+	if code := C.native_process_start(&start); code != 0 {
+		return 0, syscall.Errno(code)
+	}
+	return float64(start), nil
+}
