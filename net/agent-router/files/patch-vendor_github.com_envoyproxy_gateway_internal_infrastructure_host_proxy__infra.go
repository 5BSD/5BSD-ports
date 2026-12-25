--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/proxy_infra.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/proxy_infra.go
@@ -23,6 +23,8 @@
 	"github.com/envoyproxy/gateway/internal/xds/bootstrap"
 )
 
+var envoyBinaryPath = "envoy"
+
 // proxyContext corresponds to the context of the Envoy process.
 type proxyContext struct {
 	// cancel is the function to cancel the context passed to the Envoy process.
@@ -46,7 +48,7 @@
 	})
 
 	wg.Wait()
-	return nil
+	return i.stopRateLimit()
 }
 
 // CreateOrUpdateProxyInfra creates the managed host process, if it doesn't exist.
@@ -88,7 +90,7 @@
 			Certificate: filepath.Join(i.sdsConfigPath, common.SdsCertFilename),
 			TrustedCA:   filepath.Join(i.sdsConfigPath, common.SdsCAFilename),
 		},
-		XdsServerHost:   new("0.0.0.0"),
+		XdsServerHost:   new("127.0.0.1"),
 		AdminServerPort: new(int32(0)),
 		StatsServerPort: new(int32(0)),
 		// Always disable the topology injector in standalone mode. The topology
@@ -118,6 +120,7 @@
 			exit <- struct{}{}
 		}()
 		err := i.envoyRunner(pCtx, args,
+			func_e_api.EnvoyPath(envoyBinaryPath),
 			func_e_api.ConfigHome(i.Paths.ConfigHome),
 			func_e_api.DataHome(i.Paths.DataHome),
 			func_e_api.StateHome(i.Paths.StateHome),
@@ -126,6 +129,11 @@
 			func_e_api.EnvoyOut(i.Stdout),
 			func_e_api.EnvoyErr(i.Stderr),
 			func_e_api.EnvoyVersion(envoyVersion))
+		if err == nil && pCtx.Err() == nil {
+			// Envoy exits with status 0 after SIGTERM or /quitquitquit, and
+			// nothing starts it again.
+			err = errors.New("envoy exited without being stopped")
+		}
 		if err != nil {
 			i.Logger.Error(err, "failed to run envoy")
 			// If the Envoy process fails to start, notify an unrecoverable error so that the main control
