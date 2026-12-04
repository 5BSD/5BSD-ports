--- internal/factory/container/container.go
+++ internal/factory/container/container.go
@@ -821,2 +821,20 @@ func (c *container) SpecSetLinuxContainerResources(resources *types.LinuxContainerResources, containerMinMemory int64) error {
 	specgen := c.Spec()
+	if runtime.GOOS == "freebsd" {
+		switch {
+		case resources.GetMemoryLimitInBytes() < 0:
+			return fmt.Errorf("negative FreeBSD memory limit: %d", resources.GetMemoryLimitInBytes())
+		case resources.GetMemoryLimitInBytes() > 0:
+			return fmt.Errorf("FreeBSD hard memory limits are unsupported")
+		case resources.GetMemorySwapLimitInBytes() != 0:
+			return fmt.Errorf("FreeBSD memory-swap limits are unsupported")
+		case resources.GetOomScoreAdj() != 0:
+			return fmt.Errorf("FreeBSD OOM-score adjustment is unsupported")
+		case resources.GetCpusetMems() != "":
+			return fmt.Errorf("FreeBSD NUMA memory-node affinity is unsupported")
+		case len(resources.GetHugepageLimits()) != 0:
+			return fmt.Errorf("FreeBSD hugepage resource limits are unsupported")
+		case len(resources.GetUnified()) != 0:
+			return fmt.Errorf("unified cgroup resources are unsupported on FreeBSD")
+		}
+	}
 	specgen.SetLinuxResourcesCPUPeriod(uint64(resources.GetCpuPeriod()))
