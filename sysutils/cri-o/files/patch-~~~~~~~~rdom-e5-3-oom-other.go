--- /dev/null
+++ internal/oci/oom_platform_other.go
@@ -0,0 +1,7 @@
+//go:build !freebsd
+
+package oci
+
+func platformOOMQualifies(_ *Container) bool {
+	return true
+}
