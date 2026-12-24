--- /dev/null
+++ vendor/github.com/envoyproxy/gateway/internal/globalratelimit/runner/listen_failed_test.go
@@ -0,0 +1,69 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package runner
+
+import (
+	"context"
+	"net"
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/crypto"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/message"
+)
+
+// Upstream 1.10.1's TestStartConfigServerListenFailed, for the vendored 1.10.0
+// with the port's host-mode patches (review 1 M7): a rate-limit xDS server that
+// cannot bind its port fails Start instead of only logging it.  The port is
+// one this test holds, so the case never depends on 18001 being free.
+func TestStartConfigServerListenFailed(t *testing.T) {
+	held, err := net.Listen("tcp", net.JoinHostPort(config.HostLoopbackAddress, "0"))
+	require.NoError(t, err)
+	defer held.Close()
+
+	configHome := t.TempDir()
+	certsDir := filepath.Join(configHome, "certs", "envoy-gateway")
+	require.NoError(t, os.MkdirAll(certsDir, 0o700))
+	cfg, err := config.New(os.Stdout, os.Stderr)
+	require.NoError(t, err)
+	certs, err := crypto.GenerateCerts(cfg)
+	require.NoError(t, err)
+	require.NoError(t, os.WriteFile(filepath.Join(certsDir, "ca.crt"), certs.CACertificate, 0o600))
+	require.NoError(t, os.WriteFile(filepath.Join(certsDir, "tls.crt"), certs.EnvoyGatewayCertificate, 0o600))
+	require.NoError(t, os.WriteFile(filepath.Join(certsDir, "tls.key"), certs.EnvoyGatewayPrivateKey, 0o600))
+	cfg.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{
+		Type: egv1a1.ProviderTypeCustom,
+		Custom: &egv1a1.EnvoyGatewayCustomProvider{
+			Infrastructure: &egv1a1.EnvoyGatewayInfrastructureProvider{
+				Type: egv1a1.InfrastructureProviderTypeHost,
+				Host: &egv1a1.EnvoyGatewayHostInfrastructureProvider{
+					ConfigHome: &configHome,
+				},
+			},
+		},
+	}
+	settings := config.DefaultHostSettings()
+	settings.RateLimitXDSPort = held.Addr().(*net.TCPAddr).Port
+	cfg.Host = &settings
+
+	xdsIR := new(message.XdsIR)
+	t.Cleanup(xdsIR.Close)
+	r := New(&Config{
+		Server:       *cfg,
+		XdsIR:        xdsIR,
+		RunnerErrors: new(message.RunnerErrors),
+	})
+	require.Equal(t, held.Addr().String(), r.listenAddress())
+
+	ctx, cancel := context.WithCancel(context.Background())
+	defer cancel()
+	require.ErrorContains(t, r.Start(ctx), "failed to listen")
+}
