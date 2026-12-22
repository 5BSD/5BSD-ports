--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_infra.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_infra.go
@@ -7,18 +7,175 @@
 
 import (
 	"context"
+	"errors"
 	"fmt"
+	"os"
+	"os/exec"
+	"path/filepath"
+	"syscall"
+	"time"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
 )
 
-// TODO: add ratelimit support for host infra
+// RateLimitServiceURL is the local managed service's gRPC endpoint.
+const RateLimitServiceURL = "grpc://127.0.0.1:18081"
 
-// CreateOrUpdateRateLimitInfra creates the managed host rate limit process, if it doesn't exist.
-func (i *Infra) CreateOrUpdateRateLimitInfra(_ context.Context) error {
-	return fmt.Errorf("create/update ratelimit infrastructure is not supported yet for host infrastructure")
+// Set by the port to the packaged executable's absolute path.
+var rateLimitBinaryPath = "envoy-ratelimit"
+
+// Match the default RLS PodSpec grace in Kubernetes rate-limit resource_provider.go.
+// This is a shutdown limit, not a readiness delay or an RPC timeout.
+const rateLimitShutdownGrace = 300 * time.Second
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
+	redisTLS := "false"
+	if redis.TLS != nil {
+		redisTLS = "true"
+	}
+	// Runner contexts are cancelled before Close. The host manager owns this
+	// child until stopRateLimit, after Close has stopped the managed proxies.
+	processCtx, cancel := context.WithCancel(context.WithoutCancel(ctx))
+	cmd := exec.CommandContext(processCtx, rateLimitBinaryPath)
+	cmd.Dir = dataDir
+	cmd.Stdout, cmd.Stderr = i.Stdout, i.Stderr
+	cmd.Env = append(os.Environ(),
+		"HOST=127.0.0.1", "PORT=18080",
+		"DEBUG_HOST=127.0.0.1", "DEBUG_PORT=18082",
+		"GRPC_HOST=127.0.0.1", "GRPC_PORT=18081", "GRPC_UDS=",
+		"USE_STATSD=false", "RUNTIME_ROOT="+dataDir,
+		"RUNTIME_SUBDIRECTORY=ratelimit", "RUNTIME_WATCH_ROOT=false",
+		"CONFIG_TYPE=GRPC_XDS_SOTW",
+		"CONFIG_GRPC_XDS_SERVER_URL=127.0.0.1:18001",
+		"CONFIG_GRPC_XDS_NODE_ID=envoy-ratelimit",
+		"FORCE_START_WITHOUT_INITIAL_CONFIG=false",
+		"HEALTHY_WITH_AT_LEAST_ONE_CONFIG_LOADED=true",
+		"GRPC_SERVER_USE_TLS=true",
+		"GRPC_SERVER_TLS_CERT="+filepath.Join(certDir, "tls.crt"),
+		"GRPC_SERVER_TLS_KEY="+filepath.Join(certDir, "tls.key"),
+		"GRPC_CLIENT_TLS_CACERT="+filepath.Join(certDir, "ca.crt"),
+		"GRPC_CLIENT_TLS_SAN=localhost",
+		"CONFIG_GRPC_XDS_SERVER_USE_TLS=true",
+		"CONFIG_GRPC_XDS_CLIENT_TLS_CERT="+filepath.Join(certDir, "tls.crt"),
+		"CONFIG_GRPC_XDS_CLIENT_TLS_KEY="+filepath.Join(certDir, "tls.key"),
+		"CONFIG_GRPC_XDS_SERVER_TLS_CACERT="+filepath.Join(certDir, "ca.crt"),
+		"CONFIG_GRPC_XDS_SERVER_TLS_SAN=localhost",
+		"REDIS_SOCKET_TYPE=tcp", "REDIS_URL="+*redis.URL,
+		"REDIS_TLS="+redisTLS, "REDIS_TLS_SKIP_HOSTNAME_VERIFICATION=false",
+	)
+	// Request graceful shutdown, then bound Wait if the child does not exit.
+	cmd.Cancel = func() error {
+		err := cmd.Process.Signal(syscall.SIGTERM)
+		if errors.Is(err, os.ErrProcessDone) {
+			return nil
+		}
+		return err
+	}
+	cmd.WaitDelay = rateLimitShutdownGrace
+	if err := cmd.Start(); err != nil {
+		cancel()
+		return fmt.Errorf("start host rate-limit service: %w", err)
+	}
+	process := &rateLimitProcess{cancel: cancel, done: make(chan struct{})}
+	i.rateLimitProcess = process
+	go func() {
+		defer cancel()
+		err := cmd.Wait()
+		process.err = rateLimitWaitError(err, processCtx.Err() != nil)
+		if processCtx.Err() == nil {
+			if err == nil {
+				err = errors.New("rate-limit service exited unexpectedly")
+			}
+			i.errors.Store(fmt.Errorf("host rate-limit service: %w", err))
+		}
+		close(process.done)
+	}()
+	i.Logger.Info("started host rate-limit service", "pid", cmd.Process.Pid)
 	return nil
 }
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
