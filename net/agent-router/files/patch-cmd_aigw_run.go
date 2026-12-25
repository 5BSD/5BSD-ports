--- cmd/aigw/run.go.orig
+++ cmd/aigw/run.go
@@ -9,6 +9,7 @@
 	"bytes"
 	"context"
 	_ "embed"
+	"errors"
 	"fmt"
 	"io"
 	"log/slog"
@@ -49,6 +50,9 @@
 //go:embed envoy-gateway-config.yaml
 var envoyGatewayConfigTemplate string
 
+// Set by the 5BSD port so func-e uses the packaged Envoy binary.
+var envoyBinaryPath = "envoy"
+
 const (
 	substitutionEnvAnnotationPrefix  = "substitution.aigw.run/env/"
 	substitutionFileAnnotationPrefix = "substitution.aigw.run/file/"
@@ -72,6 +76,8 @@
 	tmpdir string
 	// udsPath is the path to the UDS socket used by the AI Gateway extproc.
 	udsPath string
+	// adminAddress is the address the admin server listens on.
+	adminAddress string
 	// adminPort is the HTTP port for the admin server.
 	adminPort int
 	// extProcLauncher is the function used to launch the external processor.
@@ -128,10 +134,14 @@
 	// Write the Envoy Gateway config which points to the resourcesDir to tell Envoy Gateway where to find the resources.
 	resourcesDir := filepath.Dir(o.egResourcesPath)
 	debugLogger.Info("Writing Envoy Gateway config", "path", o.egConfigPath)
-	err = os.WriteFile(o.egConfigPath, []byte(strings.ReplaceAll(
-		envoyGatewayConfigTemplate, "PLACEHOLDER_TMPDIR", resourcesDir),
-	), 0o600)
+	gatewayConfig := strings.ReplaceAll(envoyGatewayConfigTemplate, "PLACEHOLDER_TMPDIR", resourcesDir)
+	rateLimitConfig, err := c.rateLimitConfig()
 	if err != nil {
+		return err
+	}
+	gatewayConfig += rateLimitConfig
+	err = os.WriteFile(o.egConfigPath, []byte(gatewayConfig), 0o600)
+	if err != nil {
 		return fmt.Errorf("failed to write file %s: %w", o.egConfigPath, err)
 	}
 
@@ -147,6 +157,7 @@
 		stderr:                         stderr,
 		tmpdir:                         filepath.Dir(o.logPath), // runDir
 		udsPath:                        o.extprocUDSPath,
+		adminAddress:                   c.AdminAddress,
 		adminPort:                      c.AdminPort,
 		extProcLauncher:                o.extProcLauncher,
 		mcpSessionEncryptionIterations: c.MCPSessionEncryptionIterations,
@@ -190,7 +201,7 @@
 	egextension.RegisterEnvoyGatewayExtensionServer(s, extSrv)
 	grpc_health_v1.RegisterHealthServer(s, extSrv)
 
-	serverCtx, serverCancel := context.WithCancel(ctx)
+	serverCtx, serverCancel := context.WithCancelCause(ctx)
 
 	var extProcErr error
 	go func() {
@@ -199,7 +210,7 @@
 		case extProcErr = <-extProxDone:
 		}
 		s.GracefulStop()
-		serverCancel()
+		serverCancel(nil)
 	}()
 	go func() {
 		if err := s.Serve(lis); err != nil {
@@ -228,10 +239,36 @@
 
 	// Start the gateway server. This will block until the server is stopped.
 	// The startup hook (configured via middleware) will print the status message when Envoy is ready.
-	if err := server.ExecuteContext(serverCtx); err != nil {
-		return fmt.Errorf("failed to execute server: %w", err)
+	if err = server.ExecuteContext(serverCtx); err != nil {
+		err = fmt.Errorf("failed to execute server: %w", err)
 	}
-	return extProcErr
+	// A runner error ends the server in order, so ExecuteContext returns nil
+	// for it; without the cause the command would exit 0 after a failure.
+	return errors.Join(root.FatalRunnerError(serverCtx), err, extProcErr)
+}
+
+// rateLimitConfig returns the rateLimit section of the generated Envoy Gateway
+// configuration, or an empty string when global rate limiting is not enabled.
+func (c *cmdRun) rateLimitConfig() (string, error) {
+	if c.RateLimitRedisURL == "" {
+		return "", nil
+	}
+	timeout := gwapiv1.Duration(c.RateLimitTimeout.String())
+	// Marshal the URL as data; never interpolate it into YAML syntax.
+	section, err := yaml.Marshal(map[string]*egv1a1.RateLimit{
+		"rateLimit": {
+			Backend: egv1a1.RateLimitDatabaseBackend{
+				Type:  egv1a1.RedisBackendType,
+				Redis: &egv1a1.RateLimitRedisSettings{URL: &c.RateLimitRedisURL},
+			},
+			FailClosed: !c.RateLimitFailOpen,
+			Timeout:    &timeout,
+		},
+	})
+	if err != nil {
+		return "", fmt.Errorf("encode rate-limit configuration: %w", err)
+	}
+	return "\n" + string(section), nil
 }
 
 // newEnvoyRunMiddleware sets options for running Envoy and returns a middleware
@@ -248,6 +285,7 @@
 
 	// Override func-e XDG paths to use aigw's directories and add startup hook
 	overrides := []api.RunOption{
+		api.EnvoyPath(envoyBinaryPath),
 		api.EnvoyOut(stdout),
 		api.EnvoyErr(stderr),
 		// func-e will use these paths instead of its defaults
@@ -420,6 +458,7 @@
 	args := []string{
 		"--configBundlePath", configBundlePath,
 		"--extProcAddr", fmt.Sprintf("unix://%s", runCtx.udsPath),
+		"--adminAddress", runCtx.adminAddress,
 		"--adminPort", fmt.Sprintf("%d", runCtx.adminPort),
 		"--mcpAddr", internalapi.MCPProxyAddr,
 		"--mcpSessionEncryptionIterations", strconv.Itoa(runCtx.mcpSessionEncryptionIterations),
@@ -561,13 +600,14 @@
 }
 
 // newRunnerErrorHandler returns a callback that triggers a graceful shutdown
-// (via cancelFunc) when a critical Envoy Gateway runner fails.
-func newRunnerErrorHandler(stderr io.Writer, cancelFunc context.CancelFunc) func(string, error) {
+// (via cancelFunc) when a critical Envoy Gateway runner fails. The runner error
+// is the cause of the cancellation, for root.FatalRunnerError to find.
+func newRunnerErrorHandler(stderr io.Writer, cancelFunc context.CancelCauseFunc) func(string, error) {
 	return func(runner string, err error) {
 		if runner == string(egv1a1.LogComponentProviderRunner) ||
 			runner == string(egv1a1.LogComponentInfrastructureRunner) {
 			_, _ = fmt.Fprintf(stderr, "exiting on %s runner error: %v\n", runner, err)
-			cancelFunc()
+			cancelFunc(&root.RunnerError{Runner: runner, Err: err})
 		}
 	}
 }
