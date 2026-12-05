--- pkg/kubelet/cm/container_manager_freebsd.go.orig
+++ pkg/kubelet/cm/container_manager_freebsd.go
@@ -108,6 +108,9 @@
 
 // NewContainerManager creates FreeBSD container manager.
 func NewContainerManager(ctx context.Context, mountUtil mount.Interface, cadvisorInterface cadvisor.Interface, nodeConfig NodeConfig, failSwapOn bool, recorder record.EventRecorder, kubeClient clientset.Interface) (ContainerManager, error) {
+	if err := validateFreeBSDResourcePolicies(nodeConfig); err != nil {
+		return nil, err
+	}
 	logger := klog.FromContext(ctx)
 
 	// It is safe to invoke `MachineInfo` on cAdvisor before logically initializing cAdvisor here because
