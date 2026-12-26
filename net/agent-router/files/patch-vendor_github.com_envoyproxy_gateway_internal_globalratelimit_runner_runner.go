--- vendor/github.com/envoyproxy/gateway/internal/globalratelimit/runner/runner.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/globalratelimit/runner/runner.go
@@ -86,6 +86,17 @@
 	return &Runner{Config: *cfg}
 }
 
+// listenAddress returns the address the rate-limit xDS config server listens
+// on.  In host mode its only client is the managed local rate-limit service,
+// so it listens on loopback at the configured port.
+func (r *Runner) listenAddress() string {
+	address, port := XdsGrpcSotwConfigServerAddress, ratelimit.XdsGrpcSotwConfigServerPort
+	if r.EnvoyGateway.GetEnvoyGatewayProvider().IsRunningOnHost() {
+		address, port = config.HostLoopbackAddress, r.HostSettings().RateLimitXDSPort
+	}
+	return net.JoinHostPort(address, strconv.Itoa(port))
+}
+
 // Start starts the infrastructure runner
 func (r *Runner) Start(ctx context.Context) error {
 	r.Logger = r.Logger.WithName(r.Name()).WithValues("runner", r.Name())
@@ -108,7 +119,7 @@
 
 	// Bind the config server port before returning, so a bind failure stops
 	// startup and the readiness probe only passes once the port is open.
-	addr := net.JoinHostPort(XdsGrpcSotwConfigServerAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort))
+	addr := r.listenAddress()
 	l, err := net.Listen("tcp", addr)
 	if err != nil {
 		return fmt.Errorf("failed to listen on %s: %w", addr, err)
