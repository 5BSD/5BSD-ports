--- vendor/github.com/envoyproxy/gateway/internal/xds/translator/globalresources_host_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/xds/translator/globalresources_host_test.go
@@ -0,0 +1,43 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package translator
+
+import (
+	"testing"
+
+	tlsv3 "github.com/envoyproxy/go-control-plane/envoy/extensions/transport_sockets/tls/v3"
+	"github.com/stretchr/testify/require"
+
+	"github.com/envoyproxy/gateway/internal/ir"
+)
+
+func TestBuildEnvoyClientTLSSocketWithCA(t *testing.T) {
+	clientCert := &ir.TLSCertificate{Name: "envoy"}
+	validation := func(t *testing.T, caPath, serverName string) (string, *tlsv3.CertificateValidationContext) {
+		t.Helper()
+		socket, err := buildEnvoyClientTLSSocketWithCA(clientCert, caPath, serverName, "h2")
+		require.NoError(t, err)
+		tlsCtx := &tlsv3.UpstreamTlsContext{}
+		require.NoError(t, socket.GetTypedConfig().UnmarshalTo(tlsCtx))
+		require.Equal(t, []string{"h2"}, tlsCtx.CommonTlsContext.AlpnProtocols)
+		return tlsCtx.Sni, tlsCtx.CommonTlsContext.GetValidationContext()
+	}
+
+	t.Run("host mode checks the server name", func(t *testing.T) {
+		sni, got := validation(t, "/certs/envoy/ca.crt", "localhost")
+		require.Equal(t, "localhost", sni)
+		require.Equal(t, "/certs/envoy/ca.crt", got.GetTrustedCa().GetFilename())
+		require.Len(t, got.MatchTypedSubjectAltNames, 1)
+		require.Equal(t, "localhost", got.MatchTypedSubjectAltNames[0].GetMatcher().GetExact())
+	})
+
+	t.Run("Kubernetes mode is unchanged", func(t *testing.T) {
+		sni, got := validation(t, rateLimitClientTLSCACertFilename, "")
+		require.Empty(t, sni)
+		require.Equal(t, rateLimitClientTLSCACertFilename, got.GetTrustedCa().GetFilename())
+		require.Empty(t, got.MatchTypedSubjectAltNames)
+	})
+}
