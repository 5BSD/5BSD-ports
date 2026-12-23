--- /dev/null
+++ vendor/github.com/envoyproxy/gateway/internal/provider/kubernetes/controller_host_secrets_test.go
@@ -0,0 +1,115 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package kubernetes
+
+import (
+	"bytes"
+	"context"
+	"crypto/x509"
+	"encoding/pem"
+	"errors"
+	"io"
+	"os"
+	"path/filepath"
+	"testing"
+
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
+	if err != nil {
+		t.Fatal(err)
+	}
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
+	if err != nil {
+		t.Fatal(err)
+	}
+	secrets := CertsToSecret(cfg.ControllerNamespace, certs)
+	for _, secret := range secrets {
+		if secret.Type != corev1.SecretTypeTLS {
+			continue
+		}
+		dir := filepath.Join(home, "certs", secret.Name)
+		if err := os.MkdirAll(dir, 0700); err != nil {
+			t.Fatal(err)
+		}
+		for name, value := range secret.Data {
+			if err := os.WriteFile(filepath.Join(dir, name), value, 0600); err != nil {
+				t.Fatal(err)
+			}
+		}
+	}
+	return cfg, secrets, home
+}
+
+func TestHostOfflineSecretsUseInstalledCredentials(t *testing.T) {
+	cfg, expected, _ := hostOfflineFixture(t)
+	controller, err := NewOfflineGatewayAPIController(context.Background(), cfg, nil, new(message.ProviderResources))
+	if err != nil {
+		t.Fatal(err)
+	}
+	for _, want := range expected {
+		var got corev1.Secret
+		if err := controller.Client.Get(context.Background(), types.NamespacedName{Namespace: want.Namespace, Name: want.Name}, &got); err != nil {
+			t.Fatal(err)
+		}
+		if want.Type != corev1.SecretTypeTLS {
+			if len(got.Data[hmacSecretKey]) == 0 {
+				t.Fatal("OIDC HMAC secret missing")
+			}
+			continue
+		}
+		for key, value := range want.Data {
+			if !bytes.Equal(got.Data[key], value) {
+				t.Fatalf("offline TLS secret %s/%s differs from installed credentials", want.Name, key)
+			}
+		}
+		block, _ := pem.Decode(got.Data[corev1.TLSCertKey])
+		if block == nil {
+			t.Fatal("invalid client PEM")
+		}
+		cert, err := x509.ParseCertificate(block.Bytes)
+		if err != nil {
+			t.Fatal(err)
+		}
+		pool := x509.NewCertPool()
+		if !pool.AppendCertsFromPEM(want.Data[caCertificateKey]) {
+			t.Fatal("invalid installed CA")
+		}
+		if _, err := cert.Verify(x509.VerifyOptions{Roots: pool, KeyUsages: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth}}); err != nil {
+			t.Fatalf("offline client certificate does not verify against installed CA: %v", err)
+		}
+	}
+}
+
+func TestHostOfflineSecretsMissingCredentialFails(t *testing.T) {
+	cfg, _, home := hostOfflineFixture(t)
+	if err := os.Remove(filepath.Join(home, "certs", "envoy", "tls.crt")); err != nil {
+		t.Fatal(err)
+	}
+	_, err := NewOfflineGatewayAPIController(context.Background(), cfg, nil, new(message.ProviderResources))
+	if !errors.Is(err, os.ErrNotExist) {
+		t.Fatalf("missing host credential must fail without generating a replacement: %v", err)
+	}
+}
