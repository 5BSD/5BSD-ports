--- vendor/github.com/envoyproxy/gateway/internal/provider/kubernetes/controller_offline.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/provider/kubernetes/controller_offline.go
@@ -8,8 +8,11 @@
 import (
 	"context"
 	"fmt"
+	"os"
+	"path/filepath"
 	"slices"
 
+	corev1 "k8s.io/api/core/v1"
 	discoveryv1 "k8s.io/api/discovery/v1"
 	"k8s.io/apimachinery/pkg/apis/meta/v1/unstructured"
 	"k8s.io/apimachinery/pkg/runtime/schema"
@@ -24,6 +27,7 @@
 	"github.com/envoyproxy/gateway/internal/crypto"
 	"github.com/envoyproxy/gateway/internal/envoygateway"
 	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/infrastructure/host"
 	"github.com/envoyproxy/gateway/internal/message"
 )
 
@@ -87,6 +91,9 @@
 		return nil, fmt.Errorf("failed to generate certificates: %w", err)
 	}
 	secrets := CertsToSecret(cfg.ControllerNamespace, certs)
+	if err := loadHostOfflineSecrets(cfg, secrets); err != nil {
+		return nil, err
+	}
 	for i := range secrets {
 		if err := cli.Create(ctx, &secrets[i]); err != nil {
 			return nil, fmt.Errorf("failed to seed secret %s: %w", secrets[i].Name, err)
@@ -231,3 +238,32 @@
 		WithIndex(&gwapiv1b1.ReferenceGrant{}, refGrantFromNamespaceToKindIndex, getReferenceGrantIndexerFunc).
 		Build()
 }
+
+// loadHostOfflineSecrets uses the same credentials as the local xDS and RLS
+// servers. Independently generated fake-client TLS secrets have a different CA.
+func loadHostOfflineSecrets(cfg *config.Server, secrets []corev1.Secret) error {
+	provider := cfg.EnvoyGateway.Provider
+	if provider.Custom == nil || !provider.IsRunningOnHost() {
+		return nil
+	}
+	paths, err := host.GetPaths(provider.Custom.Infrastructure.Host)
+	if err != nil {
+		return fmt.Errorf("host secret paths: %w", err)
+	}
+	for i := range secrets {
+		secret := &secrets[i]
+		if secret.Type != corev1.SecretTypeTLS {
+			continue
+		}
+		data := make(map[string][]byte, 3)
+		for _, key := range []string{caCertificateKey, corev1.TLSCertKey, corev1.TLSPrivateKeyKey} {
+			content, err := os.ReadFile(filepath.Join(paths.CertDir(secret.Name), key))
+			if err != nil {
+				return fmt.Errorf("load host secret %s/%s: %w", secret.Name, key, err)
+			}
+			data[key] = content
+		}
+		secret.Data = data
+	}
+	return nil
+}
