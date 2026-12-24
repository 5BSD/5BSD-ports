--- /dev/null
+++ internal/oci/container_stopping_test.go
@@ -0,0 +1,19 @@
+package oci
+
+import "testing"
+
+func TestContainerStoppingAccessor(t *testing.T) {
+	c := &Container{}
+	if c.Stopping() {
+		t.Fatal("a new container is stopping")
+	}
+	if !c.SetAsStopping() {
+		t.Fatal("first SetAsStopping did not report a change")
+	}
+	if !c.Stopping() {
+		t.Fatal("Stopping false after SetAsStopping")
+	}
+	if c.SetAsStopping() {
+		t.Fatal("second SetAsStopping reported a change: the accessor must not alter the flag")
+	}
+}
