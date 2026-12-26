--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/runner/ratelimit_failure_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/runner/ratelimit_failure_test.go
@@ -0,0 +1,110 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package runner
+
+import (
+	"context"
+	"errors"
+	"io"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/ir"
+	"github.com/envoyproxy/gateway/internal/logging"
+	"github.com/envoyproxy/gateway/internal/message"
+)
+
+// rateLimitFailingManager is an infrastructure manager whose rate-limit
+// service cannot be created.
+type rateLimitFailingManager struct {
+	err error
+}
+
+func (m *rateLimitFailingManager) Close() error { return nil }
+
+func (m *rateLimitFailingManager) CreateOrUpdateProxyInfra(context.Context, *ir.Infra) error {
+	return nil
+}
+
+func (m *rateLimitFailingManager) DeleteProxyInfra(context.Context, *ir.Infra) error { return nil }
+
+func (m *rateLimitFailingManager) CreateOrUpdateRateLimitInfra(context.Context) error {
+	return m.err
+}
+
+func (m *rateLimitFailingManager) DeleteRateLimitInfra(context.Context) error { return nil }
+
+func rateLimitFailureRunner(provider *egv1a1.EnvoyGatewayProvider, err error) *Runner {
+	return &Runner{
+		Config: Config{
+			Server: config.Server{
+				EnvoyGateway: &egv1a1.EnvoyGateway{
+					EnvoyGatewaySpec: egv1a1.EnvoyGatewaySpec{
+						Provider:  provider,
+						RateLimit: &egv1a1.RateLimit{},
+					},
+				},
+				Logger: logging.DefaultLogger(io.Discard, egv1a1.LogLevelInfo),
+			},
+			RunnerErrors: &message.RunnerErrors{},
+		},
+		mgr: &rateLimitFailingManager{err: err},
+	}
+}
+
+func hostProvider() *egv1a1.EnvoyGatewayProvider {
+	return &egv1a1.EnvoyGatewayProvider{
+		Type: egv1a1.ProviderTypeCustom,
+		Custom: &egv1a1.EnvoyGatewayCustomProvider{
+			Resource: egv1a1.EnvoyGatewayResourceProvider{Type: egv1a1.ResourceProviderTypeFile},
+			Infrastructure: &egv1a1.EnvoyGatewayInfrastructureProvider{
+				Type: egv1a1.InfrastructureProviderTypeHost,
+			},
+		},
+	}
+}
+
+// A managed local rate-limit service that cannot be created is reported as
+// a runner error: nothing creates it again, so logging alone would leave
+// the gateway serving without it.
+func TestHostRateLimitCreationFailureIsRunnerError(t *testing.T) {
+	failure := errors.New("start host rate-limit service: no such file or directory")
+	r := rateLimitFailureRunner(hostProvider(), failure)
+
+	r.initializeRateLimitInfra(t.Context())
+
+	reported, ok := r.RunnerErrors.Load(r.Name())
+	require.True(t, ok, "the creation failure was only logged")
+	require.ErrorIs(t, reported, failure)
+}
+
+// A creation the shutdown interrupted is not a failure of the service.
+func TestHostRateLimitCreationFailureAfterCancelIsNotReported(t *testing.T) {
+	r := rateLimitFailureRunner(hostProvider(), context.Canceled)
+	ctx, cancel := context.WithCancel(t.Context())
+	cancel()
+
+	r.initializeRateLimitInfra(ctx)
+
+	_, ok := r.RunnerErrors.Load(r.Name())
+	require.False(t, ok)
+}
+
+// Outside host mode the failure stays a log line, as upstream has it: the
+// Kubernetes rate-limit deployment is reconciled again by its own means.
+func TestRemoteRateLimitCreationFailureIsNotReported(t *testing.T) {
+	provider := hostProvider()
+	provider.Custom.Infrastructure.Type = egv1a1.InfrastructureProviderTypeRemote
+	r := rateLimitFailureRunner(provider, errors.New("remote failure"))
+
+	r.initializeRateLimitInfra(t.Context())
+
+	_, ok := r.RunnerErrors.Load(r.Name())
+	require.False(t, ok)
+}
