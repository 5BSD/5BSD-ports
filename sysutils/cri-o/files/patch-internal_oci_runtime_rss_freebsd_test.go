--- /dev/null
+++ internal/oci/runtime_rss_freebsd_test.go
@@ -0,0 +1,17 @@
+package oci
+
+import "testing"
+
+// E5-3 review 1 M4 (design C20): the RCTL RSS path is gone; a spec that
+// carries its annotation is refused, nothing probes the runtime for it.
+func Test5BSDRemovedRSSAnnotationRefused(t *testing.T) {
+	if err := refuseRemovedRSSAnnotation(nil); err != nil {
+		t.Fatal(err)
+	}
+	if err := refuseRemovedRSSAnnotation(map[string]string{"io.5bsd.resources.rdom": "on"}); err != nil {
+		t.Fatal(err)
+	}
+	if err := refuseRemovedRSSAnnotation(map[string]string{removedRSSAnnotation: "67108864"}); err == nil {
+		t.Fatal("the removed RSS annotation was accepted")
+	}
+}
