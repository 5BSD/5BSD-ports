--- /dev/null
+++ internal/oci/resource_memory_status_freebsd.go
@@ -0,0 +1,64 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"context"
+	"fmt"
+)
+
+// RDOMMemoryStatus returns a running or created container's committed bytes
+// and its finite enforced limit (nil when unlimited) from its resource domain.
+// The readback goes to the container's runtime and runtime root (rdomTarget).
+// For an infra container the domain is the pod domain, whose committed bytes
+// include every container of the pod (design 5.4, K10).
+//
+// enforced is false, with no error, only when it is known that memory is not
+// enforced for this container: its runtime probe succeeded (cached per path for
+// the life of CRI-O) and reported no memory limits, and its own spec carries no
+// limit.  Then the RACCT statistics stay the source, as on every node before
+// E5-3.  A container whose spec carries a memory limit is enforced whatever a
+// probe says (CRI-O accepted the limit only with the capability).  A probe
+// error or an unresolved runtime is a failed readback (enforced true, error):
+// the caller withholds the numbers instead of mixing RSS into a series of
+// committed bytes (E5-3 review 2 M-B).
+func (r *Runtime) RDOMMemoryStatus(c *Container) (committed uint64, limit *uint64, enforced bool, err error) {
+	return c.rdomMemoryStatus(r.rdomTarget(c))
+}
+
+// specMemoryLimited: the container's acknowledged spec carries a positive
+// memory limit.
+func (c *Container) specMemoryLimited() bool {
+	spec := c.Spec()
+	return spec.Linux != nil && spec.Linux.Resources != nil && spec.Linux.Resources.Memory != nil &&
+		spec.Linux.Resources.Memory.Limit != nil && *spec.Linux.Resources.Memory.Limit > 0
+}
+
+func (c *Container) rdomMemoryStatus(t rdomTarget) (committed uint64, limit *uint64, enforced bool, err error) {
+	unlock := c.resourceUpdate.lock()
+	defer unlock()
+	c.opLock.RLock()
+	defer c.opLock.RUnlock()
+	if c.spoofed || c.state == nil ||
+		(c.state.Status != ContainerStateRunning && c.state.Status != ContainerStateCreated) {
+		return 0, nil, false, nil
+	}
+	if t.path == "" {
+		return 0, nil, true, fmt.Errorf("memory statistics of %s withheld: its runtime cannot be resolved (handler %q)", c.ID(), c.runtimeHandler)
+	}
+	if !c.specMemoryLimited() {
+		caps, err := rdomCapsProbe(context.Background(), t.path)
+		if err != nil {
+			return 0, nil, true, fmt.Errorf("memory statistics of %s withheld: resource-domain probe of %s failed: %w", c.ID(), t.path, err)
+		}
+		if !caps.MemoryLimit {
+			return 0, nil, false, nil
+		}
+	}
+	readback, err := readRDOMResources(t, c.ID())
+	if err != nil {
+		return 0, nil, true, err
+	}
+	committed, limit, err = memoryStatusFromReadback(readback)
+	return committed, limit, true, err
+}
