--- vendor/github.com/envoyproxy/gateway/internal/globalratelimit/runner/runner.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/globalratelimit/runner/runner.go
@@ -124,7 +124,11 @@
 }
 
 func (r *Runner) serveXdsConfigServer(ctx context.Context) {
-	addr := net.JoinHostPort(XdsGrpcSotwConfigServerAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort))
+	bindAddress := XdsGrpcSotwConfigServerAddress
+	if r.EnvoyGateway.GetEnvoyGatewayProvider().IsRunningOnHost() {
+		bindAddress = "127.0.0.1"
+	}
+	addr := net.JoinHostPort(bindAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort))
 	l, err := net.Listen("tcp", addr)
 	if err != nil {
 		r.Logger.Error(err, "failed to listen on address", "address", addr)
