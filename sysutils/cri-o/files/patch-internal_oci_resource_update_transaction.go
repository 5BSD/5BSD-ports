--- /dev/null
+++ internal/oci/resource_update_transaction.go
@@ -0,0 +1,13 @@
+package oci
+
+// update publishes memory state only after successful runtime application,
+// before another update can apply. The apply callback includes persistence.
+func (g *resourceUpdateGuard) update(apply func() error, publish func()) error {
+	unlock := g.lock()
+	defer unlock()
+	if err := apply(); err != nil {
+		return err
+	}
+	publish()
+	return nil
+}
