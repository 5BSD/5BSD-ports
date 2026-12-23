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
@@ -106,9 +117,15 @@
 	// Register xDS Config server.
 	discoveryv3.RegisterAggregatedDiscoveryServiceServer(r.grpc, serverv3.NewServer(ctx, r.cache, serverv3.CallbackFuncs{}))
 
-	// Start and listen xDS gRPC config Server.
+	// Bind the config server port before returning, so a bind failure stops
+	// startup.
+	addr := r.listenAddress()
+	l, err := net.Listen("tcp", addr)
+	if err != nil {
+		return fmt.Errorf("failed to listen on %s: %w", addr, err)
+	}
 	r.done.Go(func() {
-		r.serveXdsConfigServer(ctx)
+		r.serveXdsConfigServer(ctx, l)
 	})
 
 	// Start message subscription.
@@ -123,21 +140,14 @@
 	return err
 }
 
-func (r *Runner) serveXdsConfigServer(ctx context.Context) {
-	addr := net.JoinHostPort(XdsGrpcSotwConfigServerAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort))
-	l, err := net.Listen("tcp", addr)
-	if err != nil {
-		r.Logger.Error(err, "failed to listen on address", "address", addr)
-		return
-	}
-
+func (r *Runner) serveXdsConfigServer(ctx context.Context, l net.Listener) {
 	go func() {
 		<-ctx.Done()
 		r.Logger.Info("grpc server shutting down")
 		r.grpc.Stop()
 	}()
 
-	if err = r.grpc.Serve(l); err != nil {
+	if err := r.grpc.Serve(l); err != nil {
 		r.Logger.Error(err, "failed to start grpc based xds config server")
 	}
 }
