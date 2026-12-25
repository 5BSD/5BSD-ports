--- vendor/github.com/longhorn/go-common-libs/ns/joiner_freebsd.go.orig
+++ vendor/github.com/longhorn/go-common-libs/ns/joiner_freebsd.go
@@ -0,0 +1,7 @@
+package ns
+
+// FreeBSD does not expose Linux namespaces. As on Darwin, joining the host
+// namespace is a no-op because the current namespace is already the host one.
+func (joiners *Joiners) Join() error { return nil }
+
+func Gettid() int { return 0 }
