--- /dev/null
+++ internal/oci/resource_memory_status_freebsd.go
@@ -0,0 +1,36 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"context"
+	"fmt"
+)
+
+// RDOMMemoryStatus returns current committed bytes and finite enforced headroom.
+// It exposes values only after both the runtime and kernel capability gates pass.
+func (c *Container) RDOMMemoryStatus() (committed uint64, limit *uint64, enforced bool, err error) {
+	unlock := c.resourceUpdate.lock()
+	defer unlock()
+	c.opLock.RLock()
+	defer c.opLock.RUnlock()
+	if c.runtimePath == "" || c.spoofed || c.state == nil ||
+		(c.state.Status != ContainerStateRunning && c.state.Status != ContainerStateCreated) {
+		return 0, nil, false, nil
+	}
+	if !rdomCapsForPath(context.Background(), c.runtimePath).MemoryLimit {
+		return 0, nil, false, nil
+	}
+	readback, err := readRDOMResources(c.runtimePath, c.ID())
+	if err != nil {
+		return 0, nil, true, err
+	}
+	if readback.Memory.CommittedBytes == nil {
+		return 0, nil, true, fmt.Errorf("ocijail memory readback lacks committed bytes")
+	}
+	if readback.Memory.LimitBytes != nil && *readback.Memory.LimitBytes > 0 {
+		finite := uint64(*readback.Memory.LimitBytes)
+		limit = &finite
+	}
+	return *readback.Memory.CommittedBytes, limit, true, nil
+}
