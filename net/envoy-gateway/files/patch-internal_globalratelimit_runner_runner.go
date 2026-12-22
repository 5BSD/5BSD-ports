--- internal/globalratelimit/runner/runner.go.orig
+++ internal/globalratelimit/runner/runner.go
@@ -108,7 +108,11 @@
 
 	// Bind the config server port before returning, so a bind failure stops
 	// startup and the readiness probe only passes once the port is open.
-	addr := net.JoinHostPort(XdsGrpcSotwConfigServerAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort))
+	bindAddress := XdsGrpcSotwConfigServerAddress
+	if r.EnvoyGateway.GetEnvoyGatewayProvider().IsRunningOnHost() {
+		bindAddress = "127.0.0.1"
+	}
+	addr := net.JoinHostPort(bindAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort))
 	l, err := net.Listen("tcp", addr)
 	if err != nil {
 		return fmt.Errorf("failed to listen on %s: %w", addr, err)
