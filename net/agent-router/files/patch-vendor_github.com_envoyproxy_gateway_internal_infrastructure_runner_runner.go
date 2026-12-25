--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/runner/runner.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/runner/runner.go
@@ -195,6 +195,12 @@
 	if r.EnvoyGateway.RateLimit != nil {
 		if err := r.mgr.CreateOrUpdateRateLimitInfra(ctx); err != nil {
 			r.Logger.Error(err, "failed to create ratelimit infra")
+			if r.EnvoyGateway.Provider.IsRunningOnHost() && ctx.Err() == nil {
+				// Nothing starts the managed local rate-limit service again,
+				// and the proxies are configured to use it, so report the
+				// failure to the process instead of serving without it.
+				r.RunnerErrors.Store(r.Name(), message.NewWatchableError(err))
+			}
 		}
 		return
 	}
