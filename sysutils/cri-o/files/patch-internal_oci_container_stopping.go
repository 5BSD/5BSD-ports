--- /dev/null
+++ internal/oci/container_stopping.go
@@ -0,0 +1,13 @@
+package oci
+
+// Stopping reports whether SetAsStopping was called: the runtime manager has
+// begun stopping this container.  The flag is memory only and never reset, so
+// it says nothing after a restart of this process; the runtime's own record of
+// the request (`stop_requested` in the readback) covers that case.  A read
+// accessor only: nothing in this file changes what the flag does.
+func (c *Container) Stopping() bool {
+	c.stopLock.Lock()
+	defer c.stopLock.Unlock()
+
+	return c.stopping
+}
