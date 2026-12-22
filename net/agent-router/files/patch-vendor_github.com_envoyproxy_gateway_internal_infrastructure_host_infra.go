--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/infra.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/infra.go
@@ -49,6 +49,10 @@
 
 	// proxyContextMap store the context of each running proxy by its name for lifecycle management.
 	proxyContextMap sync.Map
+
+	// Serialize managed rate-limit start/stop; its waiter does not acquire this lock.
+	rateLimitMu      sync.Mutex
+	rateLimitProcess *rateLimitProcess
 
 	// sdsConfigPath is the path to SDS configuration files.
 	sdsConfigPath string
@@ -114,8 +118,8 @@
 
 // createSdsConfig creates the needing SDS config under certain directory.
 func createSdsConfig(dir string) error {
-	if err := file.Write(common.GetSdsCAConfigMapData(
-		filepath.Join(dir, XdsTLSCaFilename)),
+	if err := file.Write(common.GetSdsCAConfigMapDataForServer(
+		filepath.Join(dir, XdsTLSCaFilename), "localhost"),
 		filepath.Join(dir, common.SdsCAFilename)); err != nil {
 		return err
 	}
