--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_lifecycle_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_lifecycle_test.go
@@ -0,0 +1,206 @@
+package host
+
+import (
+	"context"
+	"errors"
+	"os"
+	"os/exec"
+	"path/filepath"
+	"sync/atomic"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"testing"
+)
+
+// Use the test runner's deadline; do not invent per-event timeout durations.
+func lifecycleDeadline(t *testing.T) context.Context {
+	t.Helper()
+	deadline, ok := t.Deadline()
+	if !ok {
+		t.Fatal("run lifecycle tests with -test.timeout from the guest budget")
+	}
+	ctx, cancel := context.WithDeadline(context.Background(), deadline)
+	t.Cleanup(cancel)
+	return ctx
+}
+func lifecycleWait(t *testing.T, ctx context.Context, event <-chan struct{}) {
+	t.Helper()
+	select {
+	case <-event:
+	case <-ctx.Done():
+		t.Fatal("lifecycle event did not arrive before test deadline")
+	}
+}
+func TestHostRateLimitCancelledCreation(t *testing.T) {
+	ctx, cancel := context.WithCancel(context.Background())
+	cancel()
+	manager := &Infra{}
+	if err := manager.CreateOrUpdateRateLimitInfra(ctx); !errors.Is(err, context.Canceled) {
+		t.Fatalf("cancelled creation: got %v", err)
+	}
+	if manager.rateLimitProcess != nil {
+		t.Fatal("cancelled creation installed a child")
+	}
+}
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
+		t.Fatal("RLS stopped before proxy exit")
+	default:
+	}
+	proxyExit <- struct{}{}
+	released = true
+	lifecycleWait(t, ctx, closed)
+	if closeErr != nil {
+		t.Fatalf("Close: %v", closeErr)
+	}
+	lifecycleWait(t, ctx, rlsCancelled)
+	if manager.rateLimitProcess != nil {
+		t.Fatal("Close retained RLS ownership")
+	}
+	if err := manager.Close(); err != nil {
+		t.Fatalf("second Close: %v", err)
+	}
+}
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
+		t.Fatal("Delete returned before child exit")
+	default:
+	}
+	close(exited)
+	released = true
+	lifecycleWait(t, ctx, returned)
+	if deleteErr != nil {
+		t.Fatalf("Delete: %v", deleteErr)
+	}
+	if manager.rateLimitProcess != nil {
+		t.Fatal("Delete retained child ownership")
+	}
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
+func TestHostRateLimitDoesNotObserveRunnerDone(t *testing.T) {
+	root := t.TempDir()
+	paths := &Paths{ConfigHome: filepath.Join(root, "config"), DataHome: filepath.Join(root, "data")}
+	certDir := paths.CertDir("envoy-rate-limit")
+	if err := os.MkdirAll(certDir, 0700); err != nil {
+		t.Fatal(err)
+	}
+	// No TLS operation occurs: the executable intentionally does not exist.
+	for _, name := range []string{"tls.crt", "tls.key", "ca.crt"} {
+		if err := os.WriteFile(filepath.Join(certDir, name), []byte("fixture"), 0600); err != nil {
+			t.Fatal(err)
+		}
+	}
+	url := "127.0.0.1:6379"
+	manager := &Infra{Paths: paths, EnvoyGateway: &egv1a1.EnvoyGateway{
+		RateLimit: &egv1a1.RateLimit{Backend: egv1a1.RateLimitDatabaseBackend{
+			Type: egv1a1.RedisBackendType, Redis: &egv1a1.RateLimitRedisSettings{URL: &url},
+		}},
+	}}
+	oldBinary := rateLimitBinaryPath
+	rateLimitBinaryPath = filepath.Join(root, "missing-rate-limit-executable")
+	t.Cleanup(func() { rateLimitBinaryPath = oldBinary })
+	parent := &observedRunnerContext{Context: context.Background(), done: make(chan struct{})}
+	err := manager.CreateOrUpdateRateLimitInfra(parent)
+	if !errors.Is(err, os.ErrNotExist) {
+		t.Fatalf("expected executable-start failure, got %v", err)
+	}
+	if parent.observed.Load() {
+		t.Fatal("managed RLS lifetime observed runner cancellation")
+	}
+	if manager.rateLimitProcess != nil {
+		t.Fatal("failed start retained a managed child")
+	}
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
+			if !errors.Is(err, failure) {
+				t.Fatalf("shutdown error lost: %v", err)
+			}
+			if manager.rateLimitProcess != nil {
+				t.Fatal("reaped child retained")
+			}
+		})
+	}
+}
+
+func TestHostRateLimitWaitErrors(t *testing.T) {
+	failure := errors.New("child wait failed")
+	for _, stopping := range []bool{false, true} {
+		if got := rateLimitWaitError(failure, stopping); !errors.Is(got, failure) {
+			t.Fatalf("lost wait error: %v", got)
+		}
+		if got := rateLimitWaitError(exec.ErrWaitDelay, stopping); !errors.Is(got, exec.ErrWaitDelay) {
+			t.Fatalf("lost forced wait completion: %v", got)
+		}
+	}
+	if got := rateLimitWaitError(context.Canceled, true); got != nil {
+		t.Fatalf("normal cancellation: %v", got)
+	}
+	if got := rateLimitWaitError(context.Canceled, false); !errors.Is(got, context.Canceled) {
+		t.Fatalf("unexpected cancellation lost: %v", got)
+	}
+}
