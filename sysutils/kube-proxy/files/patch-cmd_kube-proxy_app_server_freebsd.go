--- cmd/kube-proxy/app/server_freebsd.go.orig
+++ cmd/kube-proxy/app/server_freebsd.go
@@ -24,6 +24,8 @@
 	"context"
 	"errors"
 	"fmt"
+	"net"
+	"os"
 	"time"
 
 	// Enable pprof HTTP handlers.
@@ -36,9 +38,11 @@
 	"k8s.io/apimachinery/pkg/watch"
 	clientset "k8s.io/client-go/kubernetes"
 	"k8s.io/client-go/tools/cache"
+	"k8s.io/client-go/tools/events"
 	toolswatch "k8s.io/client-go/tools/watch"
 	"k8s.io/kubernetes/pkg/proxy"
 	proxyconfigapi "k8s.io/kubernetes/pkg/proxy/apis/config"
+	"k8s.io/kubernetes/pkg/proxy/healthcheck"
 	"k8s.io/kubernetes/pkg/proxy/pf"
 	proxyutil "k8s.io/kubernetes/pkg/proxy/util"
 	"k8s.io/utils/exec"
@@ -92,7 +96,18 @@
 
 // createProxier creates the proxy.Provider
 func (s *ProxyServer) createProxier(ctx context.Context, config *proxyconfigapi.KubeProxyConfiguration, dualStack, initOnly bool) (proxy.Provider, error) {
+	return s.createProxierWithPFConstructor(ctx, config, dualStack, initOnly, pf.NewProxier)
+}
+
+// A per-call constructor permits testing actual Node PodCIDR forwarding without
+// creating a host PF instance or changing a package-global constructor.
+type pfProxierConstructor func(context.Context, v1.IPFamily, exec.Interface, time.Duration, time.Duration, pf.LocalTrafficDetector, string, net.IP, events.EventRecorder, *healthcheck.ProxyHealthServer, []string, ...string) (*pf.Proxier, error)
+
+func (s *ProxyServer) createProxierWithPFConstructor(ctx context.Context, config *proxyconfigapi.KubeProxyConfiguration, dualStack, initOnly bool, newPF pfProxierConstructor) (proxy.Provider, error) {
 	logger := klog.FromContext(ctx)
+	if os.Getenv("FIVEBSD_PF_UDP_CLEANUP") != "" && (dualStack || config.DetectLocalMode != proxyconfigapi.LocalModeNodeCIDR) {
+		return nil, fmt.Errorf("UDP cleanup requires single-stack IPv4 and detect-local-mode NodeCIDR (actual PodCIDR watchdog)")
+	}
 	execer := exec.New()
 
 	localDetectors := getLocalDetectors(logger, s.PrimaryIPFamily, config, s.podCIDRs)
@@ -111,9 +126,10 @@
 			s.Recorder,
 			s.HealthzServer,
 			config.NodePortAddresses,
+			s.podCIDRs...,
 		)
 	} else {
-		proxier, err = pf.NewProxier(
+		proxier, err = newPF(
 			ctx,
 			s.PrimaryIPFamily,
 			execer,
@@ -125,5 +141,6 @@
 			s.Recorder,
 			s.HealthzServer,
 			config.NodePortAddresses,
+			s.podCIDRs...,
 		)
 	}
