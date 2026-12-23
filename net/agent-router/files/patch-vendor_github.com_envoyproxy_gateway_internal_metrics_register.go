--- vendor/github.com/envoyproxy/gateway/internal/metrics/register.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/metrics/register.go
@@ -106,7 +106,11 @@
 
 func (r *Runner) newOptions() (registerOptions, error) {
 	newOpts := registerOptions{}
-	newOpts.address = net.JoinHostPort(egv1a1.GatewayMetricsHost, fmt.Sprint(egv1a1.GatewayMetricsPort))
+	metricsHost := egv1a1.GatewayMetricsHost
+	if r.cfg.EnvoyGateway.GetEnvoyGatewayProvider().IsRunningOnHost() {
+		metricsHost = r.cfg.HostSettings().MetricsAddress
+	}
+	newOpts.address = net.JoinHostPort(metricsHost, fmt.Sprint(egv1a1.GatewayMetricsPort))
 
 	if r.cfg.EnvoyGateway.DisablePrometheus() {
 		newOpts.pullOptions.disable = true
