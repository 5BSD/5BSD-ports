--- vendor/github.com/envoyproxy/gateway/internal/xds/runner/runner.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/xds/runner/runner.go
@@ -172,6 +172,18 @@
 func (r *Runner) Close() error {
 	r.done.Wait()
 	return nil
+}
+
+// listenAddress returns the address the xDS server listens on.  In host mode
+// the managed Envoy proxies are local and connect over loopback, so the
+// host-mode setting, loopback unless configured otherwise, replaces the
+// address that serves the proxy pods in Kubernetes.
+func (r *Runner) listenAddress() string {
+	address := XdsServerAddress
+	if r.EnvoyGateway.GetEnvoyGatewayProvider().IsRunningOnHost() {
+		address = r.HostSettings().XDSAddress
+	}
+	return net.JoinHostPort(address, strconv.Itoa(XdsServerPort))
 }
 
 // Start starts the xds-server runner
@@ -251,7 +263,7 @@
 
 	// Bind the xDS port before returning, so a bind failure stops startup and
 	// the readiness probe only passes once the port is actually open.
-	addr := net.JoinHostPort(XdsServerAddress, strconv.Itoa(XdsServerPort))
+	addr := r.listenAddress()
 	l, err := net.Listen("tcp", addr)
 	if err != nil {
 		return fmt.Errorf("failed to listen on %s: %w", addr, err)
@@ -355,6 +367,17 @@
 					t.GlobalRateLimit = &translator.GlobalRateLimitSettings{
 						ServiceURL: ratelimit.GetServiceURL(r.ControllerNamespace, r.DNSDomain),
 						FailClosed: r.EnvoyGateway.RateLimit.FailClosed,
+					}
+					provider := r.EnvoyGateway.GetEnvoyGatewayProvider()
+					if provider.IsRunningOnHost() {
+						paths, err := host.GetPaths(provider.Custom.Infrastructure.Host)
+						if err != nil {
+							errChan <- fmt.Errorf("host rate-limit certificate path: %w", err)
+							return
+						}
+						t.GlobalRateLimit.ServiceURL = r.HostSettings().RateLimitServiceURL()
+						t.GlobalRateLimit.ClientCACertPath = filepath.Join(paths.CertDir("envoy"), "ca.crt")
+						t.GlobalRateLimit.ServerName = "localhost"
 					}
 					if r.EnvoyGateway.RateLimit.Timeout != nil {
 						d, err := time.ParseDuration(string(*r.EnvoyGateway.RateLimit.Timeout))
