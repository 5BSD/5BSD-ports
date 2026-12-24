--- /dev/null
+++ internal/oci/resource_update_container.go
@@ -0,0 +1,8 @@
+package oci
+
+// UpdateResourceState keeps successful runtime changes and their in-memory
+// publication in the same order on platforms requiring resource serialization.
+// Callbacks must not call NRI plugins or recursively update this container.
+func (c *Container) UpdateResourceState(apply func() error, publish func()) error {
+	return c.resourceUpdate.update(apply, publish)
+}
