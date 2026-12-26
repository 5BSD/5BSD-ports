--- vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/config.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/config.go
@@ -66,6 +66,9 @@
 	Stdout io.Writer
 	// Stderr is the writer for error output.
 	Stderr io.Writer
+	// Host holds the host-mode settings, see LoadHostSettings. Use
+	// HostSettings to read them.
+	Host *HostSettings
 	// KubernetesClient holds the controller-runtime client created by the Kubernetes provider.
 	// This is used by the infrastructure runner to create the envoy proxy and rate limit infra resources.
 	KubernetesClient *KubernetesClientHolder
