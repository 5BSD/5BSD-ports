--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_infra.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_infra.go
@@ -7,18 +7,277 @@
 
 import (
 	"context"
+	"errors"
 	"fmt"
+	"net"
+	"os"
+	"os/exec"
+	"path/filepath"
+	"slices"
+	"strconv"
+	"strings"
+	"syscall"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
 )
 
-// TODO: add ratelimit support for host infra
+// Set by the port to the packaged executable's absolute path.
+var rateLimitBinaryPath = "envoy-ratelimit"
 
-// CreateOrUpdateRateLimitInfra creates the managed host rate limit process, if it doesn't exist.
-func (i *Infra) CreateOrUpdateRateLimitInfra(_ context.Context) error {
-	return fmt.Errorf("create/update ratelimit infrastructure is not supported yet for host infrastructure")
+// rateLimitPassThroughPrefix marks the controller environment variables that
+// are handed to the managed rate-limit service, with the prefix removed.
+// Nothing else of the controller's environment reaches the service.
+const rateLimitPassThroughPrefix = "ENVOY_RATELIMIT_"
+
+// rateLimitDebugSettings are the service settings of its debug listener.  The
+// controller decides them whether or not it opens that listener, so they are
+// never taken from a pass-through variable.
+var rateLimitDebugSettings = []string{"DEBUG_ENABLED", "DEBUG_HOST", "DEBUG_PORT"}
+
+type rateLimitProcess struct {
+	cancel context.CancelFunc
+	done   chan struct{}
+	// Written by the waiter before closing done; readers join done first.
+	err error
 }
 
-// DeleteRateLimitInfra is a no-op for host infrastructure since rate limiting
-// is not yet supported, so there is nothing to clean up.
-func (i *Infra) DeleteRateLimitInfra(_ context.Context) error {
+// settings returns the host-mode settings NewInfra recorded, the defaults for
+// an Infra that was not made by NewInfra.
+func (i *Infra) settings() config.HostSettings {
+	if i.hostSettings == nil {
+		return config.DefaultHostSettings()
+	}
+	return *i.hostSettings
+}
+
+// CreateOrUpdateRateLimitInfra starts one unprivileged managed rate-limit
+// service. Its configuration is the controller's immutable startup config;
+// policies continue to update through the existing rate-limit xDS server.
+func (i *Infra) CreateOrUpdateRateLimitInfra(ctx context.Context) error {
+	if err := ctx.Err(); err != nil {
+		return err
+	}
+	cfg := i.EnvoyGateway.RateLimit
+	if cfg == nil || cfg.Backend.Type != egv1a1.RedisBackendType || cfg.Backend.Redis == nil {
+		return fmt.Errorf("host rate limiting requires a Redis backend")
+	}
+	redis := cfg.Backend.Redis
+	if redis.URLRef != nil || redis.URL == nil || *redis.URL == "" {
+		return fmt.Errorf("host rate limiting requires an explicit Redis URL; Kubernetes URL secrets are unsupported")
+	}
+	if redis.TLS != nil && redis.TLS.CertificateRef != nil {
+		return fmt.Errorf("host rate limiting cannot resolve Kubernetes Redis client certificate references")
+	}
+	if cfg.Telemetry != nil {
+		return fmt.Errorf("host rate-limit telemetry configuration is not supported")
+	}
+
+	// Serialize creation and stop. The Wait goroutine never takes this mutex,
+	// so stop may hold it while awaiting the process-exit channel.
+	i.rateLimitMu.Lock()
+	defer i.rateLimitMu.Unlock()
+	if i.rateLimitProcess != nil {
+		select {
+		case <-i.rateLimitProcess.done:
+			return fmt.Errorf("managed rate-limit service has exited")
+		default:
+			return nil
+		}
+	}
+	certDir := i.Paths.CertDir("envoy-rate-limit")
+	for _, name := range []string{"tls.crt", "tls.key", "ca.crt"} {
+		if _, err := os.Stat(filepath.Join(certDir, name)); err != nil {
+			return fmt.Errorf("host rate-limit credential %s: %w", name, err)
+		}
+	}
+	dataDir := filepath.Join(i.Paths.DataHome, "ratelimit")
+	if err := os.MkdirAll(dataDir, 0o750); err != nil {
+		return fmt.Errorf("create host rate-limit data directory: %w", err)
+	}
+	settings := i.settings()
+	env, err := rateLimitEnvironment(
+		rateLimitManagedEnvironment(settings, dataDir, certDir, *redis.URL, redis.TLS != nil),
+		os.Environ())
+	if err != nil {
+		return err
+	}
+	// Runner contexts are cancelled before Close. The host manager owns this
+	// child until stopRateLimit, after Close has stopped the managed proxies.
+	processCtx, cancel := context.WithCancel(context.WithoutCancel(ctx))
+	cmd := exec.CommandContext(processCtx, rateLimitBinaryPath)
+	cmd.Dir = dataDir
+	cmd.Stdout, cmd.Stderr = i.Stdout, i.Stderr
+	cmd.Env = env
+	// The kernel kills the service when this process exits without having
+	// stopped it (procctl(2) PROC_PDEATHSIG_CTL): nobody is left to give it a
+	// stop grace, and it keeps no state outside Redis.  An orderly stop goes
+	// through cmd.Cancel below.  The service gets its own process group, so a
+	// terminal's interrupt reaches the controller, which then stops the
+	// service in order, and not the service directly.
+	cmd.SysProcAttr = &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL, Setpgid: true}
+	// Request graceful shutdown.  WaitDelay is the configured stop grace:
+	// when it is positive the service is killed that long after the request,
+	// when it is zero the stop waits for the service to finish.
+	cmd.Cancel = func() error {
+		err := cmd.Process.Signal(syscall.SIGTERM)
+		if errors.Is(err, os.ErrProcessDone) {
+			return nil
+		}
+		return err
+	}
+	cmd.WaitDelay = settings.RateLimitStopGrace
+	if err := cmd.Start(); err != nil {
+		cancel()
+		return fmt.Errorf("start host rate-limit service: %w", err)
+	}
+	process := &rateLimitProcess{cancel: cancel, done: make(chan struct{})}
+	i.rateLimitProcess = process
+	go func() {
+		defer cancel()
+		err := cmd.Wait()
+		stopping := processCtx.Err() != nil
+		process.err = rateLimitWaitError(err, stopping)
+		if !stopping {
+			if err == nil {
+				err = errors.New("exited without being stopped")
+			}
+			i.errors.Store(fmt.Errorf("host rate-limit service: %w", err))
+		}
+		close(process.done)
+	}()
+	i.Logger.Info("started host rate-limit service", "pid", cmd.Process.Pid,
+		"http", rateLimitLoopback(settings.RateLimitHTTPPort),
+		"grpc", rateLimitLoopback(settings.RateLimitGRPCPort),
+		"xds", rateLimitLoopback(settings.RateLimitXDSPort))
 	return nil
 }
+
+func rateLimitLoopback(port int) string {
+	return net.JoinHostPort(config.HostLoopbackAddress, strconv.Itoa(port))
+}
+
+// rateLimitManagedEnvironment returns the service settings the controller
+// decides: loopback listeners on the configured ports, mutual TLS with the
+// generated local credentials, configuration over the local rate-limit xDS
+// server and the configured Redis backend.
+func rateLimitManagedEnvironment(settings config.HostSettings, dataDir, certDir, redisURL string, redisTLS bool) []string {
+	cert := filepath.Join(certDir, "tls.crt")
+	key := filepath.Join(certDir, "tls.key")
+	ca := filepath.Join(certDir, "ca.crt")
+	env := []string{
+		"HOST=" + config.HostLoopbackAddress,
+		"PORT=" + strconv.Itoa(settings.RateLimitHTTPPort),
+		"GRPC_HOST=" + config.HostLoopbackAddress,
+		"GRPC_PORT=" + strconv.Itoa(settings.RateLimitGRPCPort),
+		"GRPC_UDS=",
+		"USE_STATSD=false",
+		"RUNTIME_ROOT=" + dataDir,
+		"RUNTIME_SUBDIRECTORY=ratelimit",
+		"RUNTIME_WATCH_ROOT=false",
+		"CONFIG_TYPE=GRPC_XDS_SOTW",
+		"CONFIG_GRPC_XDS_SERVER_URL=" + rateLimitLoopback(settings.RateLimitXDSPort),
+		"CONFIG_GRPC_XDS_NODE_ID=envoy-ratelimit",
+		"FORCE_START_WITHOUT_INITIAL_CONFIG=false",
+		"HEALTHY_WITH_AT_LEAST_ONE_CONFIG_LOADED=true",
+		"GRPC_SERVER_USE_TLS=true",
+		"GRPC_SERVER_TLS_CERT=" + cert,
+		"GRPC_SERVER_TLS_KEY=" + key,
+		"GRPC_CLIENT_TLS_CACERT=" + ca,
+		"GRPC_CLIENT_TLS_SAN=localhost",
+		"CONFIG_GRPC_XDS_SERVER_USE_TLS=true",
+		"CONFIG_GRPC_XDS_CLIENT_TLS_CERT=" + cert,
+		"CONFIG_GRPC_XDS_CLIENT_TLS_KEY=" + key,
+		"CONFIG_GRPC_XDS_SERVER_TLS_CACERT=" + ca,
+		"CONFIG_GRPC_XDS_SERVER_TLS_SAN=localhost",
+		// The backend, the Redis topology and the Prometheus listener are the
+		// controller's: a pass-through must not move the service to another
+		// backend or open a metrics listener on every address.
+		"BACKEND_TYPE=redis",
+		"REDIS_TYPE=SINGLE",
+		"USE_PROMETHEUS=false",
+		"REDIS_SOCKET_TYPE=tcp",
+		"REDIS_URL=" + redisURL,
+		"REDIS_TLS=" + strconv.FormatBool(redisTLS),
+		"REDIS_TLS_SKIP_HOSTNAME_VERIFICATION=false",
+	}
+	// The debug listener serves profiles and the loaded configuration to
+	// every local user, so the service opens it only on request.
+	if settings.RateLimitDebugPort == 0 {
+		return append(env, "DEBUG_ENABLED=false")
+	}
+	return append(env,
+		"DEBUG_ENABLED=true",
+		"DEBUG_HOST="+config.HostLoopbackAddress,
+		"DEBUG_PORT="+strconv.Itoa(settings.RateLimitDebugPort))
+}
+
+// rateLimitEnvironment returns the whole environment of the managed
+// rate-limit service: the managed settings, followed by the settings that
+// environ (the controller's environment) passes through by name.  The service
+// inherits nothing else, and a pass-through variable cannot replace a setting
+// the controller decides.  Errors name variables, never their values.
+func rateLimitEnvironment(managed, environ []string) ([]string, error) {
+	decided := make(map[string]struct{}, len(managed)+len(rateLimitDebugSettings))
+	for _, setting := range managed {
+		name, _, _ := strings.Cut(setting, "=")
+		decided[name] = struct{}{}
+	}
+	for _, name := range rateLimitDebugSettings {
+		decided[name] = struct{}{}
+	}
+	var passed []string
+	for _, variable := range environ {
+		setting, ok := strings.CutPrefix(variable, rateLimitPassThroughPrefix)
+		if !ok {
+			continue
+		}
+		name, _, _ := strings.Cut(setting, "=")
+		if name == "" {
+			return nil, fmt.Errorf("environment variable %s names no rate-limit service setting", rateLimitPassThroughPrefix)
+		}
+		if _, ok := decided[name]; ok {
+			return nil, fmt.Errorf("environment variable %s%s: Envoy Gateway decides %s for its managed rate-limit service",
+				rateLimitPassThroughPrefix, name, name)
+		}
+		passed = append(passed, setting)
+	}
+	slices.Sort(passed)
+	return append(slices.Clip(managed), passed...), nil
+}
+
+// Preserve failed exits, including WaitDelay's forced SIGKILL. A requested
+// shutdown may finish normally or through the SIGTERM sent by cmd.Cancel.
+func rateLimitWaitError(err error, stopping bool) error {
+	if stopping {
+		if errors.Is(err, context.Canceled) {
+			return nil
+		}
+		var exitErr *exec.ExitError
+		if errors.As(err, &exitErr) {
+			if status, ok := exitErr.Sys().(syscall.WaitStatus); ok && status.Signaled() && status.Signal() == syscall.SIGTERM {
+				return nil
+			}
+		}
+	}
+	return err
+}
+
+func (i *Infra) stopRateLimit() error {
+	i.rateLimitMu.Lock()
+	defer i.rateLimitMu.Unlock()
+	if process := i.rateLimitProcess; process != nil {
+		process.cancel()
+		<-process.done
+		i.rateLimitProcess = nil
+		if process.err != nil {
+			return fmt.Errorf("stop host rate-limit service: %w", process.err)
+		}
+	}
+	return nil
+}
+
+// DeleteRateLimitInfra stops and reaps the managed process.
+func (i *Infra) DeleteRateLimitInfra(_ context.Context) error {
+	return i.stopRateLimit()
+}
