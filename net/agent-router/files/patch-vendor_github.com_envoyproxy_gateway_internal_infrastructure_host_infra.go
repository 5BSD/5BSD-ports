--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/infra.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/infra.go
@@ -50,6 +50,10 @@
 	// proxyContextMap store the context of each running proxy by its name for lifecycle management.
 	proxyContextMap sync.Map
 
+	// Serialize managed rate-limit start/stop; its waiter does not acquire this lock.
+	rateLimitMu      sync.Mutex
+	rateLimitProcess *rateLimitProcess
+
 	// sdsConfigPath is the path to SDS configuration files.
 	sdsConfigPath string
 
@@ -66,6 +70,10 @@
 
 	// errors is the notifier used to send async errors to the main control loop.
 	errors message.RunnerErrorNotifier
+
+	// hostSettings are the listener and managed rate-limit service settings
+	// of host mode; nil selects the defaults.
+	hostSettings *config.HostSettings
 }
 
 func NewInfra(_ context.Context, cfg *config.Server, logger logging.Logger, errors message.RunnerErrorNotifier) (*Infra, error) {
@@ -98,6 +106,7 @@
 		return nil, fmt.Errorf("failed to create sds config: %w", err)
 	}
 
+	hostSettings := cfg.HostSettings()
 	infra := &Infra{
 		Paths:             paths,
 		Logger:            logger,
@@ -108,14 +117,17 @@
 		Stderr:            cfg.Stderr,
 		envoyRunner:       func_e.Run,
 		errors:            errors,
+		hostSettings:      &hostSettings,
 	}
 	return infra, nil
 }
 
 // createSdsConfig creates the needing SDS config under certain directory.
 func createSdsConfig(dir string) error {
+	// Certificates generated for host mode name the server localhost. Those made
+	// for Kubernetes, which may be provisioned here too, name it envoy-gateway.
 	if err := file.Write(common.GetSdsCAConfigMapData(
-		filepath.Join(dir, XdsTLSCaFilename)),
+		filepath.Join(dir, XdsTLSCaFilename), "localhost"),
 		filepath.Join(dir, common.SdsCAFilename)); err != nil {
 		return err
 	}
@@ -149,7 +161,18 @@
 	}
 
 	if !missing {
-		// All files exist, nothing to do
+		// All files exist and are kept. Close what an earlier version left open
+		// to other users. Certificates may also be provisioned by other means,
+		// for example as symbolic links or files of another owner; their modes
+		// are not ours to change and do not stop the proxy from using them.
+		if err := file.RestrictPrivate(certPath); err != nil {
+			cfg.Logger.Error(err, "failed to restrict access to the certificate directory", "path", certPath)
+		}
+		for _, filename := range certFiles {
+			if err := file.RestrictPrivate(filepath.Join(certPath, filename)); err != nil {
+				cfg.Logger.Error(err, "failed to restrict access to a certificate file", "name", filename)
+			}
+		}
 		return nil
 	}
 
@@ -159,8 +182,9 @@
 		return fmt.Errorf("failed to generate certificates: %w", err)
 	}
 
-	// Create the cert directory
-	if err := os.MkdirAll(certPath, 0o750); err != nil {
+	// Create the cert directory.  It holds the private key, so only the
+	// owner may enter it and the files in it are created owner-only.
+	if err := file.MkdirPrivate(certPath); err != nil {
 		return fmt.Errorf("failed to create cert directory: %w", err)
 	}
 
@@ -172,7 +196,7 @@
 	}
 
 	for filename, content := range certMap {
-		if err := file.Write(string(content), filepath.Join(certPath, filename)); err != nil {
+		if err := file.WritePrivate(content, filepath.Join(certPath, filename)); err != nil {
 			return fmt.Errorf("failed to write %s: %w", filename, err)
 		}
 	}
