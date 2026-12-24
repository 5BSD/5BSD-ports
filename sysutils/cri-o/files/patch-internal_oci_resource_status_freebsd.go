--- /dev/null
+++ internal/oci/resource_status_freebsd.go
@@ -0,0 +1,50 @@
+//go:build freebsd && cgo
+
+package oci
+
+import (
+	"context"
+
+	"google.golang.org/protobuf/proto"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// ContainerResourceStatus reads live CPU placement from the kernel. The saved
+// OCI create spec is not authoritative after an UpdateContainerResources call.
+// On a runtime and kernel that enforce memory limits (E5-3) it also reads the
+// container's resource domain (quota, period, memory limit) through the
+// container's runtime and runtime root; a failed readback fails the status,
+// never stale data presented as live (design 4.3).  Where memory is not
+// enforced the readback is not made: E5-1/E5-2 behaviour, unchanged (review 1
+// L7).
+func (r *Runtime) ContainerResourceStatus(c *Container) (*types.ContainerResources, error) {
+	return c.resourceStatus(r.rdomTarget(c))
+}
+
+func (c *Container) resourceStatus(t rdomTarget) (*types.ContainerResources, error) {
+	unlock := c.resourceUpdate.lock()
+	defer unlock()
+	c.opLock.RLock()
+	defer c.opLock.RUnlock()
+	resources := proto.CloneOf(c.GetResources())
+	if resources == nil || resources.Linux == nil || c.spoofed || c.state == nil ||
+		(c.state.Status != ContainerStateRunning && c.state.Status != ContainerStateCreated) {
+		return resources, nil
+	}
+	cpus, err := jailCPUSetForProcess(c.state.InitPid, c.state.InitStartTime)
+	if err != nil {
+		return nil, err
+	}
+	resources.Linux.CpusetCpus = cpus
+	if t.path == "" || !rdomCapsForPath(context.Background(), t.path).MemoryLimit {
+		return resources, nil
+	}
+	readback, err := readRDOMResources(t, c.ID())
+	if err != nil {
+		return nil, err
+	}
+	if err := applyRDOMReadback(resources.Linux, readback); err != nil {
+		return nil, err
+	}
+	return resources, nil
+}
