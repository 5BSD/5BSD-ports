--- vendor/github.com/envoyproxy/gateway/internal/xds/runner/runner.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/xds/runner/runner.go
@@ -170,6 +170,18 @@
 	return nil
 }
 
+// listenAddress returns the address the xDS server listens on.  In host mode
+// the managed Envoy proxies are local and connect over loopback, so the
+// host-mode setting, loopback unless configured otherwise, replaces the
+// address that serves the proxy pods in Kubernetes.
+func (r *Runner) listenAddress() string {
+	address := XdsServerAddress
+	if r.EnvoyGateway.GetEnvoyGatewayProvider().IsRunningOnHost() {
+		address = r.HostSettings().XDSAddress
+	}
+	return net.JoinHostPort(address, strconv.Itoa(bootstrap.DefaultXdsServerPort))
+}
+
 // Start starts the xds-server runner
 func (r *Runner) Start(ctx context.Context) error {
 	r.Logger = r.Logger.WithName(r.Name()).WithValues("runner", r.Name())
@@ -242,9 +254,14 @@
 	r.grpc = grpc.NewServer(grpcOpts...)
 	registerServer(serverv3.NewServer(ctx, r.cache, r.cache), r.grpc)
 
-	// Start and listen xDS gRPC Server.
+	// Bind the xDS port before returning, so a bind failure stops startup.
+	addr := r.listenAddress()
+	l, err := net.Listen("tcp", addr)
+	if err != nil {
+		return fmt.Errorf("failed to listen on %s: %w", addr, err)
+	}
 	r.done.Go(func() {
-		r.serveXdsServer(ctx)
+		r.serveXdsServer(ctx, l)
 	})
 
 	// Do not call .Subscribe() inside Goroutine since it is supposed to be called from the same
@@ -257,14 +274,7 @@
 	return err
 }
 
-func (r *Runner) serveXdsServer(ctx context.Context) {
-	addr := net.JoinHostPort(XdsServerAddress, strconv.Itoa(bootstrap.DefaultXdsServerPort))
-	l, err := net.Listen("tcp", addr)
-	if err != nil {
-		r.Logger.Error(err, "failed to listen on address", "address", addr)
-		return
-	}
-
+func (r *Runner) serveXdsServer(ctx context.Context, l net.Listener) {
 	go func() {
 		<-ctx.Done()
 		r.Logger.Info("grpc server shutting down")
@@ -275,7 +285,7 @@
 		r.grpc.Stop()
 	}()
 
-	if err = r.grpc.Serve(l); err != nil {
+	if err := r.grpc.Serve(l); err != nil {
 		r.Logger.Error(err, "failed to start grpc based xds server")
 	}
 }
@@ -349,6 +359,17 @@
 						ServiceURL: ratelimit.GetServiceURL(r.ControllerNamespace, r.DNSDomain),
 						FailClosed: r.EnvoyGateway.RateLimit.FailClosed,
 					}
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
+					}
 					if r.EnvoyGateway.RateLimit.Timeout != nil {
 						d, err := time.ParseDuration(string(*r.EnvoyGateway.RateLimit.Timeout))
 						if err != nil {
