--- /dev/null
+++ internal/oci/resource_cpuset_freebsd.go
@@ -0,0 +1,86 @@
+//go:build freebsd && cgo
+
+package oci
+
+/*
+#include <sys/param.h>
+#include <sys/cpuset.h>
+#include <sys/user.h>
+#include <errno.h>
+
+static int read_jail_cpuset(int jid, unsigned char *bits) {
+    cpuset_t mask;
+    if (cpuset_getaffinity(CPU_LEVEL_WHICH, CPU_WHICH_JAIL, jid,
+            sizeof(mask), &mask) < 0)
+        return errno;
+    for (int cpu = 0; cpu < CPU_SETSIZE; ++cpu)
+        bits[cpu] = CPU_ISSET(cpu, &mask) ? 1 : 0;
+    return 0;
+}
+*/
+import "C"
+
+import (
+	"fmt"
+	"unsafe"
+
+	"golang.org/x/sys/unix"
+	"k8s.io/utils/cpuset"
+)
+
+type jailProcessIdentity struct {
+	pid   int
+	jid   int
+	start string
+}
+
+func readJailProcessIdentity(pid int) (jailProcessIdentity, error) {
+	if pid <= 0 {
+		return jailProcessIdentity{}, fmt.Errorf("invalid container PID %d", pid)
+	}
+	data, err := unix.SysctlRaw("kern.proc.pid", pid)
+	if err != nil {
+		return jailProcessIdentity{}, err
+	}
+	if len(data) != C.sizeof_struct_kinfo_proc {
+		return jailProcessIdentity{}, fmt.Errorf("unexpected process record length %d", len(data))
+	}
+	process := (*C.struct_kinfo_proc)(unsafe.Pointer(&data[0]))
+	return jailProcessIdentity{
+		pid: int(process.ki_pid), jid: int(process.ki_jid),
+		start: fmt.Sprintf("%d,%d", process.ki_start.tv_sec, process.ki_start.tv_usec),
+	}, nil
+}
+
+// Read the jail mask, not a process/thread mask that the workload may narrow.
+// Check identity on both sides so PID reuse or jail changes fail the read.
+func jailCPUSetForProcess(pid int, start string) (string, error) {
+	before, err := readJailProcessIdentity(pid)
+	if err != nil {
+		return "", err
+	}
+	if before.pid != pid || before.start != start || before.jid <= 0 {
+		return "", fmt.Errorf("container process identity or jail does not match")
+	}
+	mask := make([]C.uchar, C.CPU_SETSIZE)
+	if errno := C.read_jail_cpuset(C.int(before.jid), &mask[0]); errno != 0 {
+		return "", fmt.Errorf("read jail CPU affinity: %w", unix.Errno(errno))
+	}
+	after, err := readJailProcessIdentity(pid)
+	if err != nil {
+		return "", err
+	}
+	if before != after {
+		return "", fmt.Errorf("container process identity changed during affinity read")
+	}
+	cpus := make([]int, 0)
+	for cpu, present := range mask {
+		if present != 0 {
+			cpus = append(cpus, cpu)
+		}
+	}
+	if len(cpus) == 0 {
+		return "", fmt.Errorf("live jail has an empty CPU mask")
+	}
+	return cpuset.New(cpus...).String(), nil
+}
