--- /dev/null
+++ psutil/arch/freebsd/counter_compat.h
@@ -0,0 +1,25 @@
+/* Read FreeBSD counters which may be 32 or 64 bits on different kernels. */
+#ifndef PSUTIL_FREEBSD_COUNTER_COMPAT_H
+#define PSUTIL_FREEBSD_COUNTER_COMPAT_H
+#include <stdint.h>
+#include <sys/sysctl.h>
+
+static int
+psutil_counter_by_name(const char *name, uint64_t *result) {
+    union { uint32_t v32; uint64_t v64; } value = {0};
+    size_t length = sizeof(value);
+    if (sysctlbyname(name, &value, &length, NULL, 0) == -1) {
+        PyErr_SetFromErrnoWithFilename(PyExc_OSError, name);
+        return -1;
+    }
+    if (length == sizeof(value.v32))
+        *result = value.v32;
+    else if (length == sizeof(value.v64))
+        *result = value.v64;
+    else {
+        PyErr_Format(PyExc_RuntimeError, "unexpected size %zu for %s", length, name);
+        return -1;
+    }
+    return 0;
+}
+#endif
