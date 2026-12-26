--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_lifecycle_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_lifecycle_test.go
@@ -0,0 +1,374 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package host
+
+import (
+	"context"
+	"errors"
+	"io"
+	"os"
+	"os/exec"
+	"path/filepath"
+	"slices"
+	"strings"
+	"sync/atomic"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/logging"
+	"github.com/envoyproxy/gateway/internal/message"
+)
+
+// rateLimitTestRedisURL is the Redis backend the fixtures name.  No test
+// connects to it: the fixtures start no rate-limit service that would.
+const rateLimitTestRedisURL = "127.0.0.1:6379"
+
+// rateLimitTestInfra returns a host manager with a valid rate-limit
+// configuration whose directories lie under root.
+func rateLimitTestInfra(root string) *Infra {
+	url := rateLimitTestRedisURL
+	return &Infra{
+		Paths:  &Paths{ConfigHome: filepath.Join(root, "config"), DataHome: filepath.Join(root, "data")},
+		Logger: logging.DefaultLogger(io.Discard, egv1a1.LogLevelInfo),
+		EnvoyGateway: &egv1a1.EnvoyGateway{
+			RateLimit: &egv1a1.RateLimit{Backend: egv1a1.RateLimitDatabaseBackend{
+				Type: egv1a1.RedisBackendType, Redis: &egv1a1.RateLimitRedisSettings{URL: &url},
+			}},
+		},
+		errors: message.RunnerErrorNotifier{
+			RunnerName:   string(egv1a1.LogComponentInfrastructureRunner),
+			RunnerErrors: new(message.RunnerErrors),
+		},
+	}
+}
+
+// rateLimitTestCredentials creates the credential files the manager requires
+// before it starts the service.  No TLS operation reads them: no fixture
+// starts a program that would.
+func rateLimitTestCredentials(t *testing.T, manager *Infra) {
+	t.Helper()
+	certDir := manager.Paths.CertDir("envoy-rate-limit")
+	require.NoError(t, os.MkdirAll(certDir, 0o700))
+	for _, name := range []string{"tls.crt", "tls.key", "ca.crt"} {
+		require.NoError(t, os.WriteFile(filepath.Join(certDir, name), []byte("fixture"), 0o600))
+	}
+}
+
+// rateLimitTestBinary makes path the managed rate-limit executable until the
+// test ends.
+func rateLimitTestBinary(t *testing.T, path string) {
+	t.Helper()
+	old := rateLimitBinaryPath
+	rateLimitBinaryPath = path
+	t.Cleanup(func() { rateLimitBinaryPath = old })
+}
+
+// Use the test runner's deadline; do not invent per-event timeout durations.
+func lifecycleDeadline(t *testing.T) context.Context {
+	t.Helper()
+	deadline, ok := t.Deadline()
+	require.True(t, ok, "this test needs a -timeout")
+	ctx, cancel := context.WithDeadline(context.Background(), deadline)
+	t.Cleanup(cancel)
+	return ctx
+}
+
+func lifecycleWait(t *testing.T, ctx context.Context, event <-chan struct{}) {
+	t.Helper()
+	select {
+	case <-event:
+	case <-ctx.Done():
+		require.FailNow(t, "lifecycle event did not arrive before test deadline")
+	}
+}
+
+func TestHostRateLimitCancelledCreation(t *testing.T) {
+	ctx, cancel := context.WithCancel(context.Background())
+	cancel()
+	manager := &Infra{}
+	require.ErrorIs(t, manager.CreateOrUpdateRateLimitInfra(ctx), context.Canceled)
+	require.Nil(t, manager.rateLimitProcess)
+}
+
+func TestHostRateLimitCloseAfterProxyExit(t *testing.T) {
+	ctx := lifecycleDeadline(t)
+	proxyCancelled := make(chan struct{})
+	proxyExit := make(chan struct{}, 1)
+	rlsCancelled := make(chan struct{})
+	rlsExit := make(chan struct{})
+	closed := make(chan struct{})
+	manager := &Infra{rateLimitProcess: &rateLimitProcess{
+		cancel: func() { close(rlsCancelled); close(rlsExit) }, done: rlsExit,
+	}}
+	manager.proxyContextMap.Store("test-proxy", &proxyContext{
+		cancel: func() { close(proxyCancelled) }, exit: proxyExit,
+	})
+	// Release a blocked fake proxy even if an assertion fails.
+	released := false
+	t.Cleanup(func() {
+		if !released {
+			proxyExit <- struct{}{}
+		}
+	})
+	var closeErr error
+	go func() { closeErr = manager.Close(); close(closed) }()
+	lifecycleWait(t, ctx, proxyCancelled)
+	select {
+	case <-rlsCancelled:
+		require.FailNow(t, "RLS stopped before proxy exit")
+	default:
+	}
+	proxyExit <- struct{}{}
+	released = true
+	lifecycleWait(t, ctx, closed)
+	require.NoError(t, closeErr)
+	lifecycleWait(t, ctx, rlsCancelled)
+	require.Nil(t, manager.rateLimitProcess)
+	require.NoError(t, manager.Close())
+}
+
+func TestHostRateLimitDeleteJoinsChild(t *testing.T) {
+	ctx := lifecycleDeadline(t)
+	cancelled := make(chan struct{})
+	exited := make(chan struct{})
+	returned := make(chan struct{})
+	manager := &Infra{rateLimitProcess: &rateLimitProcess{
+		cancel: func() { close(cancelled) }, done: exited,
+	}}
+	released := false
+	t.Cleanup(func() {
+		if !released {
+			close(exited)
+		}
+	})
+	var deleteErr error
+	go func() { deleteErr = manager.DeleteRateLimitInfra(ctx); close(returned) }()
+	lifecycleWait(t, ctx, cancelled)
+	select {
+	case <-returned:
+		require.FailNow(t, "Delete returned before child exit")
+	default:
+	}
+	close(exited)
+	released = true
+	lifecycleWait(t, ctx, returned)
+	require.NoError(t, deleteErr)
+	require.Nil(t, manager.rateLimitProcess)
+}
+
+// Observe cancellation wiring synchronously, without a scheduling-delay assertion.
+type observedRunnerContext struct {
+	context.Context
+	done     chan struct{}
+	observed atomic.Bool
+}
+
+func (c *observedRunnerContext) Done() <-chan struct{} {
+	c.observed.Store(true)
+	return c.done
+}
+
+func TestHostRateLimitDoesNotObserveRunnerDone(t *testing.T) {
+	root := t.TempDir()
+	manager := rateLimitTestInfra(root)
+	rateLimitTestCredentials(t, manager)
+	// The executable intentionally does not exist.
+	rateLimitTestBinary(t, filepath.Join(root, "missing-rate-limit-executable"))
+	parent := &observedRunnerContext{Context: context.Background(), done: make(chan struct{})}
+	err := manager.CreateOrUpdateRateLimitInfra(parent)
+	require.ErrorIs(t, err, os.ErrNotExist)
+	require.ErrorContains(t, err, "start host rate-limit service: ")
+	require.False(t, parent.observed.Load(), "managed RLS lifetime observed runner cancellation")
+	require.Nil(t, manager.rateLimitProcess)
+}
+
+// A service that exited is not started again: creation reports it, and it
+// keeps answering nil while the service runs.
+func TestHostRateLimitCreationAfterExit(t *testing.T) {
+	manager := rateLimitTestInfra(t.TempDir())
+	done := make(chan struct{})
+	manager.rateLimitProcess = &rateLimitProcess{cancel: func() {}, done: done}
+	require.NoError(t, manager.CreateOrUpdateRateLimitInfra(context.Background()))
+	close(done)
+	require.EqualError(t, manager.CreateOrUpdateRateLimitInfra(context.Background()),
+		"managed rate-limit service has exited")
+}
+
+func TestHostRateLimitStopReportsFailure(t *testing.T) {
+	for _, operation := range []string{"Close", "Delete"} {
+		t.Run(operation, func(t *testing.T) {
+			failure := errors.New("child forced termination")
+			done := make(chan struct{})
+			manager := &Infra{rateLimitProcess: &rateLimitProcess{
+				cancel: func() { close(done) }, done: done, err: failure,
+			}}
+			var err error
+			if operation == "Close" {
+				err = manager.Close()
+			} else {
+				err = manager.DeleteRateLimitInfra(context.Background())
+			}
+			require.ErrorIs(t, err, failure)
+			require.Nil(t, manager.rateLimitProcess)
+		})
+	}
+}
+
+func TestHostRateLimitWaitErrors(t *testing.T) {
+	failure := errors.New("child wait failed")
+	for _, stopping := range []bool{false, true} {
+		require.ErrorIs(t, rateLimitWaitError(failure, stopping), failure)
+		require.ErrorIs(t, rateLimitWaitError(exec.ErrWaitDelay, stopping), exec.ErrWaitDelay)
+	}
+	require.NoError(t, rateLimitWaitError(context.Canceled, true))
+	require.ErrorIs(t, rateLimitWaitError(context.Canceled, false), context.Canceled)
+}
+
+// rateLimitTestSettings are host settings with ports no default uses, so a
+// setting that ignores the configuration shows.
+func rateLimitTestSettings() config.HostSettings {
+	settings := config.DefaultHostSettings()
+	settings.RateLimitXDSPort = 28001
+	settings.RateLimitHTTPPort = 28080
+	settings.RateLimitGRPCPort = 28081
+	return settings
+}
+
+func TestHostRateLimitManagedEnvironment(t *testing.T) {
+	const (
+		dataDir = "/data/ratelimit"
+		certDir = "/config/certs/envoy-rate-limit"
+	)
+	settings := rateLimitTestSettings()
+	env := rateLimitManagedEnvironment(settings, dataDir, certDir, rateLimitTestRedisURL, true)
+	for _, want := range []string{
+		"HOST=127.0.0.1",
+		"PORT=28080",
+		"GRPC_HOST=127.0.0.1",
+		"GRPC_PORT=28081",
+		"CONFIG_GRPC_XDS_SERVER_URL=127.0.0.1:28001",
+		"RUNTIME_ROOT=" + dataDir,
+		"GRPC_SERVER_TLS_KEY=" + certDir + "/tls.key",
+		"REDIS_URL=" + rateLimitTestRedisURL,
+		"REDIS_TLS=true",
+		"DEBUG_ENABLED=false",
+		"FORCE_START_WITHOUT_INITIAL_CONFIG=true",
+		"BACKEND_TYPE=redis",
+		"REDIS_TYPE=SINGLE",
+		"USE_PROMETHEUS=false",
+	} {
+		if !slices.Contains(env, want) {
+			t.Errorf("managed environment lacks %s", want)
+		}
+	}
+	for _, setting := range env {
+		if strings.HasPrefix(setting, "DEBUG_HOST=") || strings.HasPrefix(setting, "DEBUG_PORT=") {
+			t.Errorf("no debug port is configured, but the environment has %s", setting)
+		}
+	}
+
+	settings.RateLimitDebugPort = 28082
+	env = rateLimitManagedEnvironment(settings, dataDir, certDir, rateLimitTestRedisURL, false)
+	for _, want := range []string{
+		"REDIS_TLS=false",
+		"DEBUG_ENABLED=true",
+		"DEBUG_HOST=127.0.0.1",
+		"DEBUG_PORT=28082",
+	} {
+		if !slices.Contains(env, want) {
+			t.Errorf("managed environment with a debug port lacks %s", want)
+		}
+	}
+	if slices.Contains(env, "DEBUG_ENABLED=false") {
+		t.Error("a debug port is configured, but the environment disables the listener")
+	}
+
+	seen := make(map[string]struct{}, len(env))
+	for _, setting := range env {
+		name, _, found := strings.Cut(setting, "=")
+		if !found {
+			t.Errorf("managed setting %q has no value", setting)
+		}
+		if _, twice := seen[name]; twice {
+			t.Errorf("managed environment sets %s twice", name)
+		}
+		seen[name] = struct{}{}
+	}
+}
+
+func TestHostRateLimitEnvironment(t *testing.T) {
+	managed := []string{"HOST=127.0.0.1", "PORT=18080", "DEBUG_ENABLED=false"}
+
+	t.Run("only prefixed variables pass", func(t *testing.T) {
+		got, err := rateLimitEnvironment(managed, []string{
+			"OPENAI_API_KEY=parent-secret",
+			"PATH=/sbin:/bin",
+			"ENVOY_RATELIMIT_REDIS_AUTH_FILE=/usr/local/etc/redis.auth",
+			"ENVOY_GATEWAY_HOST_RATELIMIT_GRPC_PORT=28081",
+			"ENVOY_RATELIMIT_LOG_LEVEL=debug",
+			"ENVOY_RATELIMIT_EMPTY=",
+		})
+		require.NoError(t, err)
+		want := append(slices.Clone(managed),
+			"EMPTY=", "LOG_LEVEL=debug", "REDIS_AUTH_FILE=/usr/local/etc/redis.auth")
+		require.Equal(t, want, got)
+	})
+
+	t.Run("nothing passes from an environment without the prefix", func(t *testing.T) {
+		got, err := rateLimitEnvironment(managed, []string{"HOME=/root", "REDIS_AUTH=parent-secret"})
+		require.NoError(t, err)
+		require.Equal(t, managed, got)
+	})
+
+	t.Run("the result does not share the managed settings", func(t *testing.T) {
+		spare := make([]string, len(managed), len(managed)+1)
+		copy(spare, managed)
+		_, err := rateLimitEnvironment(spare, []string{"ENVOY_RATELIMIT_LOG_LEVEL=debug"})
+		require.NoError(t, err)
+		require.Empty(t, spare[:cap(spare)][len(spare)], "a pass-through setting was written into the caller's slice")
+	})
+
+	for _, refusal := range []struct {
+		name, variable, want string
+	}{
+		{
+			name:     "managed setting",
+			variable: "ENVOY_RATELIMIT_PORT=1",
+			want:     "environment variable ENVOY_RATELIMIT_PORT: Envoy Gateway decides PORT for its managed rate-limit service",
+		},
+		{
+			name:     "debug setting the controller left out",
+			variable: "ENVOY_RATELIMIT_DEBUG_HOST=0.0.0.0",
+			want:     "environment variable ENVOY_RATELIMIT_DEBUG_HOST: Envoy Gateway decides DEBUG_HOST for its managed rate-limit service",
+		},
+		{
+			name:     "no setting name",
+			variable: "ENVOY_RATELIMIT_=value",
+			want:     "environment variable ENVOY_RATELIMIT_ names no rate-limit service setting",
+		},
+	} {
+		t.Run(refusal.name, func(t *testing.T) {
+			_, err := rateLimitEnvironment(managed, []string{refusal.variable})
+			require.EqualError(t, err, refusal.want)
+		})
+	}
+}
+
+// A pass-through cannot select another backend or Redis topology, or open the
+// Prometheus listener: the controller decides those settings.
+func TestHostRateLimitEnvironmentBackendDecided(t *testing.T) {
+	managed := rateLimitManagedEnvironment(rateLimitTestSettings(), "/data/ratelimit",
+		"/config/certs/envoy-rate-limit", rateLimitTestRedisURL, false)
+	for _, name := range []string{"BACKEND_TYPE", "REDIS_TYPE", "USE_PROMETHEUS"} {
+		variable := rateLimitPassThroughPrefix + name + "=x"
+		if got, err := rateLimitEnvironment(managed, []string{variable}); err == nil {
+			t.Errorf("accepted %s: %q", variable, got)
+		}
+	}
+}
