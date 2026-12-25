--- vendor/github.com/longhorn/go-common-libs/types/namespace_freebsd.go.orig
+++ vendor/github.com/longhorn/go-common-libs/types/namespace_freebsd.go
@@ -0,0 +1,5 @@
+package types
+
+func (ns Namespace) Flag() uintptr {
+	return 0
+}
