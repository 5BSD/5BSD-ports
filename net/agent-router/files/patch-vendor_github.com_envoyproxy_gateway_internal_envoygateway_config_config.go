--- vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/config.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/config.go
@@ -9,6 +9,7 @@
 	"errors"
 	"fmt"
 	"io"
+	"os"
 	"time"
 
 	"k8s.io/apimachinery/pkg/util/validation/field"
@@ -63,6 +64,9 @@
 	Stdout io.Writer
 	// Stderr is the writer for error output.
 	Stderr io.Writer
+	// Host holds the host-mode settings read from the environment.  Use
+	// HostSettings to read them.
+	Host *HostSettings
 	// KubernetesClient holds the controller-runtime client created by the Kubernetes provider.
 	// This is used by the infrastructure runner to create the envoy proxy and rate limit infra resources.
 	KubernetesClient *KubernetesClientHolder
@@ -112,6 +116,10 @@
 
 // New returns a Server with default parameters.
 func New(stdout, stderr io.Writer) (*Server, error) {
+	hostSettings, err := HostSettingsFromEnvironment(os.LookupEnv)
+	if err != nil {
+		return nil, err
+	}
 	return &Server{
 		EnvoyGateway:                 egv1a1.DefaultEnvoyGateway(),
 		ControllerNamespace:          env.Lookup("ENVOY_GATEWAY_NAMESPACE", DefaultNamespace),
@@ -125,6 +133,7 @@
 		Elected:                      make(chan struct{}),
 		ProviderReady:                make(chan struct{}),
 		KubernetesClient:             NewKubernetesClientHolder(),
+		Host:                         &hostSettings,
 	}, nil
 }
 
