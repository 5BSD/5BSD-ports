--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/sds_identity_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/sds_identity_test.go
@@ -0,0 +1,80 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package host
+
+import (
+	"crypto/x509"
+	"encoding/json"
+	"encoding/pem"
+	"io"
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/crypto"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/infrastructure/common"
+)
+
+// The proxies must accept the certificates generated for either provider.
+func TestSdsAcceptsGeneratedCertificates(t *testing.T) {
+	dir := t.TempDir()
+	require.NoError(t, createSdsConfig(dir))
+	data, err := os.ReadFile(filepath.Join(dir, common.SdsCAFilename))
+	require.NoError(t, err)
+	names := sdsServerNames(t, data)
+	require.ElementsMatch(t, []string{"envoy-gateway", "localhost"}, names)
+
+	for _, provider := range []egv1a1.ProviderType{egv1a1.ProviderTypeCustom, egv1a1.ProviderTypeKubernetes} {
+		t.Run(string(provider), func(t *testing.T) {
+			cfg, err := config.New(io.Discard, io.Discard)
+			require.NoError(t, err)
+			cfg.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{Type: provider}
+			certs, err := crypto.GenerateCerts(cfg)
+			require.NoError(t, err)
+			block, _ := pem.Decode(certs.EnvoyGatewayCertificate)
+			require.NotNil(t, block)
+			cert, err := x509.ParseCertificate(block.Bytes)
+			require.NoError(t, err)
+			accepted := false
+			for _, name := range names {
+				accepted = accepted || cert.VerifyHostname(name) == nil
+			}
+			require.True(t, accepted, "accepted names %v, certificate names %v", names, cert.DNSNames)
+		})
+	}
+}
+
+func TestSdsKubernetesIdentity(t *testing.T) {
+	require.Equal(t, []string{"envoy-gateway"}, sdsServerNames(t, []byte(common.GetSdsCAConfigMapData("ca.crt"))))
+}
+
+func sdsServerNames(t *testing.T, data []byte) []string {
+	t.Helper()
+	var doc struct {
+		Resources []struct {
+			ValidationContext struct {
+				Names []struct {
+					Type    string `json:"san_type"`
+					Matcher struct {
+						Exact string `json:"exact"`
+					} `json:"matcher"`
+				} `json:"match_typed_subject_alt_names"`
+			} `json:"validation_context"`
+		} `json:"resources"`
+	}
+	require.NoError(t, json.Unmarshal(data, &doc))
+	require.Len(t, doc.Resources, 1)
+	var names []string
+	for _, name := range doc.Resources[0].ValidationContext.Names {
+		require.Equal(t, "DNS", name.Type)
+		names = append(names, name.Matcher.Exact)
+	}
+	return names
+}
