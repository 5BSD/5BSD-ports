--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/proxy_infra.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/proxy_infra.go
@@ -46,7 +46,7 @@
 	})
 
 	wg.Wait()
-	return nil
+	return i.stopRateLimit()
 }
 
 // CreateOrUpdateProxyInfra creates the managed host process, if it doesn't exist.
@@ -88,7 +88,7 @@
 			Certificate: filepath.Join(i.sdsConfigPath, common.SdsCertFilename),
 			TrustedCA:   filepath.Join(i.sdsConfigPath, common.SdsCAFilename),
 		},
-		XdsServerHost:   new("0.0.0.0"),
+		XdsServerHost:   new("127.0.0.1"),
 		AdminServerPort: new(int32(0)),
 		StatsServerPort: new(int32(0)),
 		// Always disable the topology injector in standalone mode. The topology
