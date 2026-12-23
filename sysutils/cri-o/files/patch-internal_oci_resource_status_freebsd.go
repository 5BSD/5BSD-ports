--- /dev/null
+++ internal/oci/resource_status_freebsd.go
@@ -0,0 +1,51 @@
+//go:build freebsd && cgo
+
+package oci
+
+import (
+	"context"
+	"fmt"
+	"google.golang.org/protobuf/proto"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// ResourceStatus reads live CPU placement from the kernel. The saved OCI
+// create spec is not authoritative after an UpdateContainerResources call.
+func (c *Container) ResourceStatus() (*types.ContainerResources, error) {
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
+	if c.runtimePath != "" {
+		caps := rdomCapsForPath(context.Background(), c.runtimePath)
+		if caps.CPUQuota || caps.MemoryLimit {
+			readback, err := readRDOMResources(c.runtimePath, c.ID())
+			if err != nil {
+				return nil, err
+			}
+			if readback.CPU.QuotaUS != nil {
+				resources.Linux.CpuQuota = *readback.CPU.QuotaUS
+			}
+			if readback.CPU.PeriodUS != nil {
+				if *readback.CPU.PeriodUS > 1_000_000 {
+					return nil, fmt.Errorf("ocijail returned an invalid CPU period: %d", *readback.CPU.PeriodUS)
+				}
+				resources.Linux.CpuPeriod = int64(*readback.CPU.PeriodUS)
+			}
+			if readback.Memory.LimitBytes != nil {
+				resources.Linux.MemoryLimitInBytes = *readback.Memory.LimitBytes
+			}
+		}
+	}
+	return resources, nil
+}
