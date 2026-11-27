--- pkg/kubelet/eviction/eviction_manager.go.orig
+++ pkg/kubelet/eviction/eviction_manager.go
@@ -534,6 +534,9 @@
 func (m *managerImpl) emptyDirLimitEviction(logger klog.Logger, podStats statsapi.PodStats, pod *v1.Pod) bool {
 	podVolumeUsed := make(map[string]*resource.Quantity)
 	for _, volume := range podStats.VolumeStats {
+		if volume.UsedBytes == nil {
+			continue
+		}
 		podVolumeUsed[volume.Name] = resource.NewQuantity(int64(*volume.UsedBytes), resource.BinarySI)
 	}
 	for i := range pod.Spec.Volumes {
