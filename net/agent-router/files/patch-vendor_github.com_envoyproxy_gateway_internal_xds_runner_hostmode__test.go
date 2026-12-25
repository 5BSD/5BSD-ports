--- vendor/github.com/envoyproxy/gateway/internal/xds/runner/hostmode_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/xds/runner/hostmode_test.go
@@ -0,0 +1,59 @@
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
+	"github.com/envoyproxy/gateway/internal/xds/bootstrap"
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
+// The host-mode xDS server is for the managed local proxies: it listens on
+// loopback unless the host settings select another address.
+func TestHostModeXdsListenAddress(t *testing.T) {
+	port := strconv.Itoa(bootstrap.DefaultXdsServerPort)
+
+	defaults := config.DefaultHostSettings()
+	r := &Runner{Config: Config{Server: hostModeServer(t, &defaults)}}
+	require.Equal(t, net.JoinHostPort(config.HostLoopbackAddress, port), r.listenAddress())
+
+	configured := config.DefaultHostSettings()
+	configured.XDSAddress = "0.0.0.0"
+	r = &Runner{Config: Config{Server: hostModeServer(t, &configured)}}
+	require.Equal(t, net.JoinHostPort("0.0.0.0", port), r.listenAddress())
+}
+
+// Kubernetes mode keeps its address whatever the host settings say.
+func TestKubernetesXdsListenAddress(t *testing.T) {
+	cfg, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+	r := &Runner{Config: Config{Server: *cfg}}
+	require.Equal(t, net.JoinHostPort(XdsServerAddress, strconv.Itoa(bootstrap.DefaultXdsServerPort)), r.listenAddress())
+}
