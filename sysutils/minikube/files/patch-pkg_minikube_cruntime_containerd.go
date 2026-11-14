--- pkg/minikube/cruntime/containerd.go.orig
+++ pkg/minikube/cruntime/containerd.go
@@ -522,6 +522,18 @@
 		return nil
 	}
 
+	// The preload archive includes containerd's metadata databases. Replacing
+	// them on an initialized runtime loses container ownership while shims
+	// remain alive, leaving duplicate listeners on a subsequent kubeadm run.
+	populated, err := containerdHasWorkloads(r.Runner)
+	if err != nil {
+		return errors.Wrap(err, "checking containerd before preload")
+	}
+	if populated {
+		klog.Info("Containerd already has workloads, skipping preload extraction")
+		return nil
+	}
+
 	k8sVersion := cc.KubernetesConfig.KubernetesVersion
 	cRuntime := cc.KubernetesConfig.ContainerRuntime
 
@@ -632,3 +644,24 @@
 func (r *Containerd) ImagesPreloaded(imgs []string) bool {
 	return containerdImagesPreloaded(r.Runner, imgs)
 }
+
+// containerdHasWorkloads checks every namespace because the archive replaces
+// the shared metadata database, not just Kubernetes image records.
+func containerdHasWorkloads(runner command.Runner) (bool, error) {
+	rr, err := runner.RunCmd(exec.Command("sudo", "ctr", "namespaces", "list", "--quiet"))
+	if err != nil {
+		return false, err
+	}
+	for _, namespace := range strings.Fields(rr.Stdout.String()) {
+		for _, kind := range []string{"containers", "tasks"} {
+			rr, err := runner.RunCmd(exec.Command("sudo", "ctr", "--namespace", namespace, kind, "list", "--quiet"))
+			if err != nil {
+				return false, err
+			}
+			if strings.TrimSpace(rr.Stdout.String()) != "" {
+				return true, nil
+			}
+		}
+	}
+	return false, nil
+}
