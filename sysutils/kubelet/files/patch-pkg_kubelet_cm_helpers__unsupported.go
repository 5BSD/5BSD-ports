--- pkg/kubelet/cm/helpers_unsupported.go.orig
+++ pkg/kubelet/cm/helpers_unsupported.go
@@ -25,28 +25,6 @@
 	"k8s.io/klog/v2"
 	kubeletconfig "k8s.io/kubernetes/pkg/kubelet/apis/config"
 )
-
-const (
-	MinShares = 0
-	MaxShares = 0
-
-	SharesPerCPU  = 0
-	MilliCPUToCPU = 0
-
-	QuotaPeriod      = 0
-	MinQuotaPeriod   = 0
-	MinMilliCPULimit = 0
-)
-
-// MilliCPUToQuota converts milliCPU and period to CFS quota values.
-func MilliCPUToQuota(milliCPU, period int64) int64 {
-	return 0
-}
-
-// MilliCPUToShares converts the milliCPU to CFS shares.
-func MilliCPUToShares(milliCPU int64) uint64 {
-	return 0
-}
 
 // ResourceConfigForPod takes the input pod and outputs the cgroup resource config.
 func ResourceConfigForPod(pod *v1.Pod, enforceCPULimit bool, cpuPeriod uint64, enforceMemoryQoS bool, memoryReservationPolicy kubeletconfig.MemoryReservationPolicy) *ResourceConfig {
