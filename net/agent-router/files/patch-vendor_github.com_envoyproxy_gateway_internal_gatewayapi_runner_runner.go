--- vendor/github.com/envoyproxy/gateway/internal/gatewayapi/runner/runner.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/gatewayapi/runner/runner.go
@@ -202,9 +202,21 @@
 	if r.EnvoyGateway.Provider.IsRunningOnKubernetes() {
 		cacheOption.CacheDir = "/var/lib/eg/wasm"
 	} else {
-		h, _ := os.UserHomeDir() // Assume we always get the home directory.
+		h, err := os.UserHomeDir()
+		if err != nil {
+			r.Logger.Error(err, "failed to start wasm cache: no home directory for the cache")
+			return
+		}
 		cacheOption.CacheDir = path.Join(h, ".eg", "wasm")
 	}
+	serverOptions := wasm.ServerOptions{
+		Salt:      salt,
+		TLSConfig: tlsConfig,
+	}
+	if r.EnvoyGateway.Provider.IsRunningOnHost() {
+		// The only clients are the managed local Envoy proxies.
+		serverOptions.BindAddress = config.HostLoopbackAddress
+	}
 	// Create the file directory if it does not exist.
 	if err = os.MkdirAll(cacheOption.CacheDir, 0o755); err != nil {
 		r.Logger.Error(err, "Failed to create Wasm cache directory")
@@ -212,10 +224,7 @@
 	}
 	r.wasmCache = wasm.NewHTTPServerWithFileCache(
 		// HTTP server options
-		wasm.ServerOptions{
-			Salt:      salt,
-			TLSConfig: tlsConfig,
-		},
+		serverOptions,
 		cacheOption, r.ControllerNamespace, r.Logger)
 	r.wasmCache.Start(ctx)
 }
