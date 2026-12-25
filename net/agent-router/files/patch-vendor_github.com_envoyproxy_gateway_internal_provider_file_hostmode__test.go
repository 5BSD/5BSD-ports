--- vendor/github.com/envoyproxy/gateway/internal/provider/file/hostmode_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/provider/file/hostmode_test.go
@@ -0,0 +1,40 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package file
+
+import (
+	"io"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+)
+
+// In host mode the health probes are served on loopback, on the port the host
+// settings select; every other deployment keeps its address.
+func TestHealthProbeAddress(t *testing.T) {
+	server, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+	require.Equal(t, ":8081", healthProbeAddress(server))
+
+	server.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{
+		Type: egv1a1.ProviderTypeCustom,
+		Custom: &egv1a1.EnvoyGatewayCustomProvider{
+			Infrastructure: &egv1a1.EnvoyGatewayInfrastructureProvider{
+				Type: egv1a1.InfrastructureProviderTypeHost,
+				Host: &egv1a1.EnvoyGatewayHostInfrastructureProvider{},
+			},
+		},
+	}
+	require.Equal(t, "127.0.0.1:18082", healthProbeAddress(server))
+
+	settings := config.DefaultHostSettings()
+	settings.HealthPort = 28003
+	server.Host = &settings
+	require.Equal(t, "127.0.0.1:28003", healthProbeAddress(server))
+}
