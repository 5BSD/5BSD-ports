--- vendor/github.com/envoyproxy/gateway/internal/globalratelimit/runner/hostmode_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/globalratelimit/runner/hostmode_test.go
@@ -0,0 +1,61 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package runner
+
+import (
+	"io"
+	"net"
+	"strconv"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/infrastructure/kubernetes/ratelimit"
+)
+
+func hostModeServer(t *testing.T, settings *config.HostSettings) config.Server {
+	t.Helper()
+	cfg, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+	cfg.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{
+		Type: egv1a1.ProviderTypeCustom,
+		Custom: &egv1a1.EnvoyGatewayCustomProvider{
+			Infrastructure: &egv1a1.EnvoyGatewayInfrastructureProvider{
+				Type: egv1a1.InfrastructureProviderTypeHost,
+				Host: &egv1a1.EnvoyGatewayHostInfrastructureProvider{},
+			},
+		},
+	}
+	cfg.Host = settings
+	return *cfg
+}
+
+// The host-mode rate-limit xDS server has one client, the managed local
+// rate-limit service: it listens on loopback, at the configured port.
+func TestHostModeConfigServerListenAddress(t *testing.T) {
+	defaults := config.DefaultHostSettings()
+	r := New(&Config{Server: hostModeServer(t, &defaults)})
+	require.Equal(t,
+		net.JoinHostPort(config.HostLoopbackAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort)),
+		r.listenAddress())
+
+	configured := config.DefaultHostSettings()
+	configured.RateLimitXDSPort = 28001
+	r = New(&Config{Server: hostModeServer(t, &configured)})
+	require.Equal(t, net.JoinHostPort(config.HostLoopbackAddress, "28001"), r.listenAddress())
+}
+
+// Kubernetes mode keeps its address and port.
+func TestKubernetesConfigServerListenAddress(t *testing.T) {
+	cfg, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+	r := New(&Config{Server: *cfg})
+	require.Equal(t,
+		net.JoinHostPort(XdsGrpcSotwConfigServerAddress, strconv.Itoa(ratelimit.XdsGrpcSotwConfigServerPort)),
+		r.listenAddress())
+}
