--- pkg/kubelet/kuberuntime/kuberuntime_container_freebsd.go.orig
+++ pkg/kubelet/kuberuntime/kuberuntime_container_freebsd.go
@@ -22,6 +22,7 @@
 	"context"
 
 	"k8s.io/api/core/v1"
+	"k8s.io/apimachinery/pkg/api/resource"
 	runtimeapi "k8s.io/cri-api/pkg/apis/runtime/v1"
 	"k8s.io/kubernetes/pkg/kubelet/cm"
 	kubecontainer "k8s.io/kubernetes/pkg/kubelet/container"
@@ -37,13 +38,20 @@
 	}
 	config.Linux = &runtimeapi.LinuxContainerConfig{
 		SecurityContext: sc,
+		Resources:       freeBSDContainerResources(container),
 	}
 	return nil
 }
 
+// CRI uses its Linux resource envelope for the FreeBSD runtime. Preserve bytes
+// from the container limit; runtime enforcement/accounting is platform-specific.
+func freeBSDContainerResources(container *v1.Container) *runtimeapi.LinuxContainerResources {
+	return &runtimeapi.LinuxContainerResources{MemoryLimitInBytes: container.Resources.Limits.Memory().Value()}
+}
+
 // generateContainerResources generates platform specific container resources config for runtime
 func (m *kubeGenericRuntimeManager) generateContainerResources(_ context.Context, pod *v1.Pod, container *v1.Container) *runtimeapi.ContainerResources {
-	return nil
+	return &runtimeapi.ContainerResources{Linux: freeBSDContainerResources(container)}
 }
 
 // generateUpdatePodSandboxResourcesRequest generates platform specific podsandox resources config for runtime
@@ -52,11 +60,51 @@
 }
 
 func toKubeContainerResources(statusResources *runtimeapi.ContainerResources) *kubecontainer.ContainerResources {
-	return nil
+	var cStatusResources *kubecontainer.ContainerResources
+	runtimeStatusResources := statusResources.GetLinux()
+	if runtimeStatusResources != nil {
+		var cpuLimit, memLimit, cpuRequest *resource.Quantity
+		if runtimeStatusResources.CpuPeriod > 0 {
+			milliCPU := cm.QuotaToMilliCPU(runtimeStatusResources.CpuQuota, runtimeStatusResources.CpuPeriod)
+			if milliCPU > 0 {
+				cpuLimit = resource.NewMilliQuantity(milliCPU, resource.DecimalSI)
+			}
+		}
+		if runtimeStatusResources.CpuShares > 0 {
+			milliCPU := cm.SharesToMilliCPU(runtimeStatusResources.CpuShares)
+			if milliCPU > 0 {
+				cpuRequest = resource.NewMilliQuantity(milliCPU, resource.DecimalSI)
+			}
+		}
+		if runtimeStatusResources.MemoryLimitInBytes > 0 {
+			memLimit = resource.NewQuantity(runtimeStatusResources.MemoryLimitInBytes, resource.BinarySI)
+		}
+		if cpuLimit != nil || memLimit != nil || cpuRequest != nil {
+			cStatusResources = &kubecontainer.ContainerResources{
+				CPULimit:    cpuLimit,
+				CPURequest:  cpuRequest,
+				MemoryLimit: memLimit,
+			}
+		}
+	}
+	return cStatusResources
 }
 
 func toKubeContainerUser(statusUser *runtimeapi.ContainerUser) *kubecontainer.ContainerUser {
-	return nil
+	if statusUser == nil {
+		return nil
+	}
+
+	user := &kubecontainer.ContainerUser{}
+	if statusUser.GetLinux() != nil {
+		user.Linux = &kubecontainer.LinuxContainerUser{
+			UID:                statusUser.GetLinux().GetUid(),
+			GID:                statusUser.GetLinux().GetGid(),
+			SupplementalGroups: statusUser.GetLinux().GetSupplementalGroups(),
+		}
+	}
+
+	return user
 }
 
 func (m *kubeGenericRuntimeManager) GetContainerSwapBehavior(pod *v1.Pod, container *v1.Container) types.SwapBehavior {
