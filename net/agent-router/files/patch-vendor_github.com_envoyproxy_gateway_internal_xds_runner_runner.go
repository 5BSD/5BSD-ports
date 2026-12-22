--- vendor/github.com/envoyproxy/gateway/internal/xds/runner/runner.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/xds/runner/runner.go
@@ -348,6 +348,17 @@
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
+						t.GlobalRateLimit.ServiceURL = host.RateLimitServiceURL
+						t.GlobalRateLimit.ClientCACertPath = filepath.Join(paths.CertDir("envoy"), "ca.crt")
+						t.GlobalRateLimit.ServerName = "localhost"
 					}
 					if r.EnvoyGateway.RateLimit.Timeout != nil {
 						d, err := time.ParseDuration(string(*r.EnvoyGateway.RateLimit.Timeout))
