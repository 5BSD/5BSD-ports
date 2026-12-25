--- vendor/github.com/envoyproxy/gateway/internal/metrics/hostmode_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/metrics/hostmode_test.go
@@ -0,0 +1,60 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package metrics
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
+// The host-mode metrics endpoint listens on loopback unless the host settings
+// select another address; Kubernetes mode keeps its address.
+func TestMetricsListenAddress(t *testing.T) {
+	port := strconv.Itoa(egv1a1.GatewayMetricsPort)
+
+	defaults := config.DefaultHostSettings()
+	server := hostModeServer(t, &defaults)
+	opts, err := New(&server).newOptions()
+	require.NoError(t, err)
+	require.Equal(t, net.JoinHostPort(config.HostLoopbackAddress, port), opts.address)
+
+	configured := config.DefaultHostSettings()
+	configured.MetricsAddress = "192.0.2.1"
+	server = hostModeServer(t, &configured)
+	opts, err = New(&server).newOptions()
+	require.NoError(t, err)
+	require.Equal(t, net.JoinHostPort("192.0.2.1", port), opts.address)
+
+	kubernetes, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+	opts, err = New(kubernetes).newOptions()
+	require.NoError(t, err)
+	require.Equal(t, net.JoinHostPort(egv1a1.GatewayMetricsHost, port), opts.address)
+}
