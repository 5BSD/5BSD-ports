--- cmd/aigw/run.go.orig
+++ cmd/aigw/run.go
@@ -8,7 +8,9 @@
 import (
 	"bytes"
 	"context"
+	"crypto/rand"
 	_ "embed"
+	"errors"
 	"fmt"
 	"io"
 	"log/slog"
@@ -17,6 +19,7 @@
 	"path/filepath"
 	"strconv"
 	"strings"
+	"syscall"
 	"time"
 
 	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
@@ -72,6 +75,8 @@
 	tmpdir string
 	// udsPath is the path to the UDS socket used by the AI Gateway extproc.
 	udsPath string
+	// adminAddress is the address the admin server listens on.
+	adminAddress string
 	// adminPort is the HTTP port for the admin server.
 	adminPort int
 	// extProcLauncher is the function used to launch the external processor.
@@ -83,6 +88,10 @@
 	mcpSessionEncryptionIterations int
 	// fileIDEncryptionIterations is the number of iterations for Files/Batch API id encryption key derivation.
 	fileIDEncryptionIterations int
+	// fileIDEncryptionSeed is the Files/Batch API id encryption seed used when the environment does not set one.
+	fileIDEncryptionSeed string
+	// mcpSessionEncryptionSeed is the MCP session encryption seed used when the environment does not set one.
+	mcpSessionEncryptionSeed string
 }
 
 // run starts the AI Gateway locally for a given configuration.
@@ -128,10 +137,14 @@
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
 
@@ -147,6 +160,7 @@
 		stderr:                         stderr,
 		tmpdir:                         filepath.Dir(o.logPath), // runDir
 		udsPath:                        o.extprocUDSPath,
+		adminAddress:                   c.AdminAddress,
 		adminPort:                      c.AdminPort,
 		extProcLauncher:                o.extProcLauncher,
 		mcpSessionEncryptionIterations: c.MCPSessionEncryptionIterations,
@@ -160,6 +174,15 @@
 	if err != nil {
 		return err
 	}
+	// Unless the environment sets one, use a random Files/Batch API id encryption seed. It is saved in
+	// the config home, so ids stay valid across runs.
+	if os.Getenv(fileIDEncryptionSeedEnvVar) == "" {
+		runCtx.fileIDEncryptionSeed = fileIDSeedForRun(filepath.Join(o.ConfigHome, fileIDEncryptionSeedFile), stderr)
+	}
+	// Likewise for the MCP session encryption seed.
+	if os.Getenv(mcpSessionEncryptionSeedEnvVar) == "" {
+		runCtx.mcpSessionEncryptionSeed = mcpSessionSeedForRun(filepath.Join(o.ConfigHome, mcpSessionEncryptionSeedFile), stderr)
+	}
 	fakeClient, extProxDone, listenerPort, err := runCtx.writeEnvoyResourcesAndRunExtProc(ctx, aiGatewayResourcesYaml)
 	if err != nil {
 		return fmt.Errorf("failed to write envoy resources and run extproc: %w", err)
@@ -170,7 +193,7 @@
 	}
 
 	// Set up middleware with XDG directories and startup hook now that we know listenerPort
-	redirectEnvoyStdio := newEnvoyRunMiddleware(&o.Directories, o.runID, start, listenerPort, stdout, stderr)
+	redirectEnvoyStdio := newEnvoyRunMiddleware(&o.Directories, o.runID, start, listenerHost(c.ListenAddress), listenerPort, stdout, stderr)
 	ctx = middleware.WithRunMiddleware(ctx, redirectEnvoyStdio)
 
 	lis, err := net.Listen("tcp", "localhost:1061")
@@ -187,10 +210,11 @@
 	if err != nil {
 		return err
 	}
+	extSrv.SetStandaloneListenerAddress(c.ListenAddress)
 	egextension.RegisterEnvoyGatewayExtensionServer(s, extSrv)
 	grpc_health_v1.RegisterHealthServer(s, extSrv)
 
-	serverCtx, serverCancel := context.WithCancel(ctx)
+	serverCtx, serverCancel := context.WithCancelCause(ctx)
 
 	var extProcErr error
 	go func() {
@@ -199,7 +223,7 @@
 		case extProcErr = <-extProxDone:
 		}
 		s.GracefulStop()
-		serverCancel()
+		serverCancel(nil)
 	}()
 	go func() {
 		if err := s.Serve(lis); err != nil {
@@ -228,21 +252,63 @@
 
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
+	timeout := gatewayDuration(c.RateLimitTimeout)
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
 
+// maxGatewayDuration is the longest duration gatewayDuration can write.
+const maxGatewayDuration = 99999 * time.Second
+
+// gatewayDuration writes d, a whole number of milliseconds, in the Gateway API's
+// format, which has no fractions: 1.5s is "1s500ms".
+func gatewayDuration(d time.Duration) gwapiv1.Duration {
+	seconds, millis := d/time.Second, d%time.Second/time.Millisecond
+	switch {
+	case millis == 0:
+		return gwapiv1.Duration(fmt.Sprintf("%ds", seconds))
+	case seconds == 0:
+		return gwapiv1.Duration(fmt.Sprintf("%dms", millis))
+	}
+	return gwapiv1.Duration(fmt.Sprintf("%ds%dms", seconds, millis))
+}
+
 // newEnvoyRunMiddleware sets options for running Envoy and returns a middleware
 // that configures Envoy I/O, XDG directories, and sets up a startup hook to print the ready message.
-func newEnvoyRunMiddleware(dirs *xdg.Directories, runID string, start time.Time, listenerPort int, stdout, stderr io.Writer) func(next api.RunFunc) api.RunFunc {
+func newEnvoyRunMiddleware(dirs *xdg.Directories, runID string, start time.Time, host string, listenerPort int, stdout, stderr io.Writer) func(next api.RunFunc) api.RunFunc {
 	// Define startup hook that will be called when Envoy admin is ready
 	startupHook := func(_ context.Context, adminClient admin.AdminClient, _ string) error {
 		// Print a status message without any timestamp formatting
 		startDuration := time.Since(start).Round(100 * time.Millisecond)
-		_, _ = fmt.Fprintf(stderr, "Envoy AI Gateway listening on http://localhost:%d (admin http://localhost:%d) after %v\n",
-			listenerPort, adminClient.Port(), startDuration)
+		_, _ = fmt.Fprintf(stderr, "Envoy AI Gateway listening on http://%s (admin http://localhost:%d) after %v\n",
+			net.JoinHostPort(host, strconv.Itoa(listenerPort)), adminClient.Port(), startDuration)
 		return nil
 	}
 
@@ -384,20 +450,113 @@
 const (
 	// fileIDEncryptionSeedEnvVar sets the Files/Batch API id encryption seed for `aigw run`.
 	fileIDEncryptionSeedEnvVar = "AIGW_FILE_ID_ENCRYPTION_SEED"
+	// fileIDEncryptionSeedFile is where `aigw run` saves the random Files/Batch API id encryption seed
+	// it uses when the environment does not set one, in the config home.
+	fileIDEncryptionSeedFile = "file-id-encryption-seed"
 	// mcpSessionEncryptionSeedEnvVar sets the MCP session encryption seed for `aigw run`.
 	mcpSessionEncryptionSeedEnvVar = "AIGW_MCP_SESSION_ENCRYPTION_SEED"
+	// mcpSessionEncryptionSeedFile is where `aigw run` saves the random MCP session encryption seed
+	// it uses when the environment does not set one, in the config home.
+	mcpSessionEncryptionSeedFile = "mcp-session-encryption-seed"
 )
 
+// fileIDSeedForRun returns the Files/Batch API id encryption seed to use when the environment does
+// not set one. It is read from seedPath; when missing or empty, a random seed is generated and saved
+// there, so ids issued by one run stay valid after a restart. If the seed cannot be saved, a warning
+// is written to stderr and the generated seed is used for this run only.
+func fileIDSeedForRun(seedPath string, stderr io.Writer) string {
+	seed, err := loadOrCreateSeed(seedPath)
+	if err != nil {
+		_, _ = fmt.Fprintf(stderr, "warning: failed to save the Files/Batch API id encryption seed (%v): "+
+			"file and batch ids will not be valid after a restart. Set %s to use a fixed seed.\n", err, fileIDEncryptionSeedEnvVar)
+	}
+	return seed
+}
+
+// mcpSessionSeedForRun returns the MCP session encryption seed to use when the environment does not
+// set one. It is read from seedPath; when missing or empty, a random seed is generated and saved
+// there, so session ids issued by one run can still be decrypted after a restart (the backend
+// sessions they refer to only survive if the backends keep them; stdio MCP servers do not). If the
+// seed cannot be saved, a warning is written to stderr and the generated seed is used for this run
+// only.
+func mcpSessionSeedForRun(seedPath string, stderr io.Writer) string {
+	seed, err := loadOrCreateSeed(seedPath)
+	if err != nil {
+		_, _ = fmt.Fprintf(stderr, "warning: failed to save the MCP session encryption seed (%v): "+
+			"MCP session ids will not be valid after a restart. Set %s to use a fixed seed.\n", err, mcpSessionEncryptionSeedEnvVar)
+	}
+	return seed
+}
+
+// loadOrCreateSeed returns the seed saved at path, creating it with a random value if there is
+// none or it is empty. Creation holds an exclusive lock on a file next to it, so concurrent runs
+// agree on a single seed: a run that waits for the lock reads the seed saved by the other.
+// On error, it returns a random seed that is not saved.
+func loadOrCreateSeed(path string) (string, error) {
+	seed := rand.Text()
+	if stored := readSeed(path); stored != "" {
+		return stored, nil
+	}
+	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
+		return seed, err
+	}
+	lock, err := os.OpenFile(path+".lock", os.O_CREATE|os.O_RDWR, 0o600)
+	if err != nil {
+		return seed, err
+	}
+	defer lock.Close()                                                    // Closing the file releases the lock.
+	if err = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX); err != nil { //nolint:gosec // a file descriptor always fits in an int.
+		return seed, err
+	}
+	// Another run may have saved a seed while this one waited for the lock.
+	if stored := readSeed(path); stored != "" {
+		return stored, nil
+	}
+	// Write the seed to a temporary file and rename it in place, so readers that don't take
+	// the lock never see a partially written seed.
+	tmp, err := os.CreateTemp(filepath.Dir(path), ".seed-*")
+	if err != nil {
+		return seed, err
+	}
+	defer os.Remove(tmp.Name()) //nolint:errcheck // gone after a successful rename.
+	_, err = tmp.WriteString(seed + "\n")
+	if closeErr := tmp.Close(); err == nil {
+		err = closeErr
+	}
+	if err == nil {
+		err = os.Rename(tmp.Name(), path)
+	}
+	return seed, err
+}
+
+// readSeed returns the seed saved at path, or an empty string if there is none.
+func readSeed(path string) string {
+	raw, err := os.ReadFile(path)
+	if err != nil {
+		return ""
+	}
+	return strings.TrimSpace(string(raw))
+}
+
 // setEncryptionSeeds puts the encryption seeds from the environment into the filter config. They are
 // delivered through the config bundle rather than as extproc arguments, so they never appear on a
-// process command line. When unset, the extproc falls back to its default seeds.
+// process command line. When neither the environment nor the saved seeds set them, the extproc falls
+// back to its default seeds.
 func (runCtx *runCmdContext) setEncryptionSeeds(filterCfg *filterapi.Config) {
-	if seed := os.Getenv(fileIDEncryptionSeedEnvVar); seed != "" {
+	seed := os.Getenv(fileIDEncryptionSeedEnvVar)
+	if seed == "" {
+		seed = runCtx.fileIDEncryptionSeed
+	}
+	if seed != "" {
 		filterCfg.FileIDEncryption = &filterapi.FileIDEncryption{Seed: seed, Iterations: runCtx.fileIDEncryptionIterations}
 	}
-	if seed := os.Getenv(mcpSessionEncryptionSeedEnvVar); seed != "" && filterCfg.MCPConfig != nil {
+	mcpSeed := os.Getenv(mcpSessionEncryptionSeedEnvVar)
+	if mcpSeed == "" {
+		mcpSeed = runCtx.mcpSessionEncryptionSeed
+	}
+	if mcpSeed != "" && filterCfg.MCPConfig != nil {
 		filterCfg.MCPConfig.SessionEncryption = &filterapi.MCPSessionEncryption{
-			Seed:       seed,
+			Seed:       mcpSeed,
 			Iterations: runCtx.mcpSessionEncryptionIterations,
 		}
 	}
@@ -420,6 +579,7 @@
 	args := []string{
 		"--configBundlePath", configBundlePath,
 		"--extProcAddr", fmt.Sprintf("unix://%s", runCtx.udsPath),
+		"--adminAddress", runCtx.adminAddress,
 		"--adminPort", fmt.Sprintf("%d", runCtx.adminPort),
 		"--mcpAddr", internalapi.MCPProxyAddr,
 		"--mcpSessionEncryptionIterations", strconv.Itoa(runCtx.mcpSessionEncryptionIterations),
@@ -561,13 +721,14 @@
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
@@ -582,3 +743,13 @@
 	}
 	return p
 }
+
+// listenerHost is the host to print in the gateway URL for the given listen address:
+// localhost for loopback and unspecified (all interfaces) addresses, the address itself otherwise.
+func listenerHost(listenAddress string) string {
+	ip := net.ParseIP(listenAddress)
+	if ip == nil || ip.IsLoopback() || ip.IsUnspecified() {
+		return "localhost"
+	}
+	return listenAddress
+}
