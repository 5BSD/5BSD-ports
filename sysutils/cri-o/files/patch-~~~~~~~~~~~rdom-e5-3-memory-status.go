--- /dev/null
+++ internal/oci/resource_memory_status_freebsd.go
@@ -0,0 +1,36 @@
+//go:build freebsd
+
+package oci
+
+import "context"
+
+// RDOMMemoryStatus returns a running or created container's committed bytes
+// and its finite enforced limit (nil when unlimited) from its resource domain.
+// enforced is false, with no error, when the container's runtime or the kernel
+// does not enforce memory limits (no readback is made: the RACCT statistics
+// stay the source).  The readback goes to the container's runtime and runtime
+// root (rdomTarget).  For an infra container the domain is the pod domain,
+// whose committed bytes include every container of the pod (design 5.4, K10).
+func (r *Runtime) RDOMMemoryStatus(c *Container) (committed uint64, limit *uint64, enforced bool, err error) {
+	return c.rdomMemoryStatus(r.rdomTarget(c))
+}
+
+func (c *Container) rdomMemoryStatus(t rdomTarget) (committed uint64, limit *uint64, enforced bool, err error) {
+	unlock := c.resourceUpdate.lock()
+	defer unlock()
+	c.opLock.RLock()
+	defer c.opLock.RUnlock()
+	if t.path == "" || c.spoofed || c.state == nil ||
+		(c.state.Status != ContainerStateRunning && c.state.Status != ContainerStateCreated) {
+		return 0, nil, false, nil
+	}
+	if !rdomCapsForPath(context.Background(), t.path).MemoryLimit {
+		return 0, nil, false, nil
+	}
+	readback, err := readRDOMResources(t, c.ID())
+	if err != nil {
+		return 0, nil, true, err
+	}
+	committed, limit, err = memoryStatusFromReadback(readback)
+	return committed, limit, true, err
+}
