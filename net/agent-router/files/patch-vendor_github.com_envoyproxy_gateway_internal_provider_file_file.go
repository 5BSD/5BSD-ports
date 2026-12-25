--- vendor/github.com/envoyproxy/gateway/internal/provider/file/file.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/provider/file/file.go
@@ -9,9 +9,11 @@
 	"context"
 	"errors"
 	"fmt"
+	"net"
 	"net/http"
 	"os"
 	"path/filepath"
+	"strconv"
 	"strings"
 	"sync"
 	"sync/atomic"
@@ -30,6 +32,9 @@
 	"github.com/envoyproxy/gateway/internal/utils/path"
 )
 
+// healthProbePort is the port upstream serves the health probes on.
+const healthProbePort = "8081"
+
 type Provider struct {
 	paths        []string
 	logger       logr.Logger
@@ -39,6 +44,8 @@
 	store        *resourcesStore
 	status       *StatusHandler
 	envoyGateway *egv1a1.EnvoyGateway
+	// healthAddress is the address the health probes are served on.
+	healthAddress string
 
 	// ready indicates whether the provider can start watching filesystem events.
 	ready atomic.Bool
@@ -71,7 +78,19 @@
 		status:       statusHandler,
 		envoyGateway: svr.EnvoyGateway,
 		errors:       errors,
+
+		healthAddress: healthProbeAddress(svr),
 	}, nil
+}
+
+// healthProbeAddress returns upstream's address, except in host mode.  There
+// only the host itself probes the controller, and the network stack is shared
+// with services for which 8081 is a common choice.
+func healthProbeAddress(svr *config.Server) string {
+	if svr.EnvoyGateway.GetEnvoyGatewayProvider().IsRunningOnHost() {
+		return net.JoinHostPort(config.HostLoopbackAddress, strconv.Itoa(svr.HostSettings().HealthPort))
+	}
+	return net.JoinHostPort("", healthProbePort)
 }
 
 func (p *Provider) Type() egv1a1.ProviderType {
@@ -100,8 +119,15 @@
 	// workers tracks the goroutines that write to shared state so Start can
 	// block until they've actually exited, rather than returning as soon as
 	// ctx is cancelled while they're still running.
+	//
+	// They end with ctx, so cancel it before waiting: after a panic below, the
+	// caller's ctx is still live, and waiting for it would hide the panic.
+	ctx, cancel := context.WithCancel(ctx)
 	var workers sync.WaitGroup
-	defer workers.Wait()
+	defer func() {
+		cancel()
+		workers.Wait()
+	}()
 	workers.Go(func() {
 		p.startReconciling(ctx, wg)
 	})
@@ -234,7 +260,7 @@
 
 	mux := http.NewServeMux()
 	srv := &http.Server{
-		Addr:              ":8081",
+		Addr:              p.healthAddress,
 		Handler:           mux,
 		MaxHeaderBytes:    1 << 20,
 		IdleTimeout:       90 * time.Second, // matches http.DefaultTransport keep-alive timeout
