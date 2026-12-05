--- pkg/kubelet/kuberuntime/kuberuntime_sandbox.go.orig
+++ pkg/kubelet/kuberuntime/kuberuntime_sandbox.go
@@ -175,6 +175,12 @@
 		},
 	}
 
+	// FreeBSD infrastructure sandboxes use jails, which cannot enforce seccomp.
+	// Workload profiles still pass through determineEffectiveSecurityContext.
+	if runtime.GOOS == "freebsd" {
+		lc.SecurityContext.Seccomp.ProfileType = runtimeapi.SecurityProfile_Unconfined
+	}
+
 	sysctls := make(map[string]string)
 	if pod.Spec.SecurityContext != nil {
 		for _, c := range pod.Spec.SecurityContext.Sysctls {
