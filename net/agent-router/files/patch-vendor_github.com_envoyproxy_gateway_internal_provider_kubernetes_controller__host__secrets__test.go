--- vendor/github.com/envoyproxy/gateway/internal/provider/kubernetes/controller_host_secrets_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/provider/kubernetes/controller_host_secrets_test.go
@@ -0,0 +1,87 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package kubernetes
+
+import (
+	"context"
+	"crypto/x509"
+	"encoding/pem"
+	"io"
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+	corev1 "k8s.io/api/core/v1"
+	"k8s.io/apimachinery/pkg/types"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/crypto"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/message"
+)
+
+func hostOfflineFixture(t *testing.T) (*config.Server, []corev1.Secret, string) {
+	t.Helper()
+	cfg, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+	home := t.TempDir()
+	cfg.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{
+		Type: egv1a1.ProviderTypeCustom,
+		Custom: &egv1a1.EnvoyGatewayCustomProvider{
+			Infrastructure: &egv1a1.EnvoyGatewayInfrastructureProvider{
+				Type: egv1a1.InfrastructureProviderTypeHost,
+				Host: &egv1a1.EnvoyGatewayHostInfrastructureProvider{ConfigHome: &home},
+			},
+		},
+	}
+	certs, err := crypto.GenerateCerts(cfg)
+	require.NoError(t, err)
+	secrets := CertsToSecret(cfg.ControllerNamespace, certs)
+	for _, secret := range secrets {
+		if secret.Type != corev1.SecretTypeTLS {
+			continue
+		}
+		dir := filepath.Join(home, "certs", secret.Name)
+		require.NoError(t, os.MkdirAll(dir, 0o700))
+		for name, value := range secret.Data {
+			require.NoError(t, os.WriteFile(filepath.Join(dir, name), value, 0o600))
+		}
+	}
+	return cfg, secrets, home
+}
+
+func TestHostOfflineSecretsUseInstalledCredentials(t *testing.T) {
+	cfg, expected, _ := hostOfflineFixture(t)
+	controller, err := NewOfflineGatewayAPIController(context.Background(), cfg, nil, new(message.ProviderResources))
+	require.NoError(t, err)
+	for _, want := range expected {
+		var got corev1.Secret
+		require.NoError(t, controller.Client.Get(context.Background(), types.NamespacedName{Namespace: want.Namespace, Name: want.Name}, &got))
+		if want.Type != corev1.SecretTypeTLS {
+			require.NotEmpty(t, got.Data[hmacSecretKey])
+			continue
+		}
+		for key, value := range want.Data {
+			require.Equal(t, value, got.Data[key], "offline TLS secret %s/%s differs from installed credentials", want.Name, key)
+		}
+		block, _ := pem.Decode(got.Data[corev1.TLSCertKey])
+		require.NotNil(t, block)
+		cert, err := x509.ParseCertificate(block.Bytes)
+		require.NoError(t, err)
+		pool := x509.NewCertPool()
+		require.True(t, pool.AppendCertsFromPEM(want.Data[caCertificateKey]))
+		_, err = cert.Verify(x509.VerifyOptions{Roots: pool, KeyUsages: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth}})
+		require.NoError(t, err)
+	}
+}
+
+func TestHostOfflineSecretsMissingCredentialFails(t *testing.T) {
+	cfg, _, home := hostOfflineFixture(t)
+	require.NoError(t, os.Remove(filepath.Join(home, "certs", "envoy", "tls.crt")))
+	_, err := NewOfflineGatewayAPIController(context.Background(), cfg, nil, new(message.ProviderResources))
+	require.ErrorIs(t, err, os.ErrNotExist)
+}
