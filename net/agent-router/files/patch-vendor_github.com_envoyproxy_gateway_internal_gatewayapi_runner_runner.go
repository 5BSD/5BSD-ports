--- vendor/github.com/envoyproxy/gateway/internal/gatewayapi/runner/runner.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/gatewayapi/runner/runner.go
@@ -227,6 +227,14 @@
 		h, _ := os.UserHomeDir() // Assume we always get the home directory.
 		cacheOption.CacheDir = path.Join(h, ".eg", "wasm")
 	}
+	serverOptions := wasm.ServerOptions{
+		Salt:      salt,
+		TLSConfig: tlsConfig,
+	}
+	if r.EnvoyGateway.Provider.IsRunningOnHost() {
+		// The only clients are the managed local Envoy proxies.
+		serverOptions.ListenAddr = wasm.LoopbackListenAddr
+	}
 	// Create the file directory if it does not exist.
 	if err = os.MkdirAll(cacheOption.CacheDir, 0o755); err != nil {
 		r.Logger.Error(err, "Failed to create Wasm cache directory")
@@ -234,10 +242,7 @@
 	}
 	r.wasmCache = wasm.NewHTTPServerWithFileCache(
 		// HTTP server options
-		wasm.ServerOptions{
-			Salt:      salt,
-			TLSConfig: tlsConfig,
-		},
+		serverOptions,
 		cacheOption, r.ControllerNamespace, r.DNSDomain, r.Logger)
 	r.wasmCache.Start(ctx)
 }
