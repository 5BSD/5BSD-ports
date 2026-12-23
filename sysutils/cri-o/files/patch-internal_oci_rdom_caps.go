--- /dev/null
+++ internal/oci/rdom_caps.go
@@ -0,0 +1,15 @@
+package oci
+
+// RDOMCaps are the resource controls a runtime handler really enforces
+// through resource domains on this node (design kubernetes-e5-runtime-
+// enforcement.md 2.2 and 3.4).  The zero value is "none": every limit the
+// runtime cannot apply stays rejected before any side effect.
+type RDOMCaps struct {
+	// CPUQuota: CRI cpu_quota and cpu_period are applied as a domain CPU
+	// bandwidth limit (the runtime lists "cpu.quota" and its kernel has
+	// RDOM_CAP_CPU_BANDWIDTH).
+	CPUQuota bool
+	// MemoryLimit: hard memory limit and OOM evidence are applied by the
+	// runtime on a kernel with RDOM_CAP_MEMORY.
+	MemoryLimit bool
+}
