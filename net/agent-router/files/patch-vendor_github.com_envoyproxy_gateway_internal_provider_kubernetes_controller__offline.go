--- vendor/github.com/envoyproxy/gateway/internal/provider/kubernetes/controller_offline.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/provider/kubernetes/controller_offline.go
@@ -8,22 +8,31 @@
 import (
 	"context"
 	"fmt"
+	"os"
+	"path/filepath"
 	"slices"
 
+	corev1 "k8s.io/api/core/v1"
 	discoveryv1 "k8s.io/api/discovery/v1"
 	"k8s.io/apimachinery/pkg/apis/meta/v1/unstructured"
+	"k8s.io/apimachinery/pkg/runtime"
 	"k8s.io/apimachinery/pkg/runtime/schema"
+	"k8s.io/apimachinery/pkg/util/managedfields"
 	"k8s.io/apimachinery/pkg/util/sets"
+	clientgoapplyconfigurations "k8s.io/client-go/applyconfigurations"
+	clientgoscheme "k8s.io/client-go/kubernetes/scheme"
 	"sigs.k8s.io/controller-runtime/pkg/client"
 	"sigs.k8s.io/controller-runtime/pkg/client/fake"
 	"sigs.k8s.io/controller-runtime/pkg/reconcile"
 	gwapiv1 "sigs.k8s.io/gateway-api/apis/v1"
 	gwapiv1b1 "sigs.k8s.io/gateway-api/apis/v1beta1"
+	"sigs.k8s.io/structured-merge-diff/v6/typed"
 
 	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
 	"github.com/envoyproxy/gateway/internal/crypto"
 	"github.com/envoyproxy/gateway/internal/envoygateway"
 	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/infrastructure/host"
 	"github.com/envoyproxy/gateway/internal/message"
 )
 
@@ -87,6 +96,9 @@
 		return nil, fmt.Errorf("failed to generate certificates: %w", err)
 	}
 	secrets := CertsToSecret(cfg.ControllerNamespace, certs)
+	if err := loadHostOfflineSecrets(cfg, secrets); err != nil {
+		return nil, err
+	}
 	for i := range secrets {
 		if err := cli.Create(ctx, &secrets[i]); err != nil {
 			return nil, fmt.Errorf("failed to seed secret %s: %w", secrets[i].Name, err)
@@ -161,6 +173,23 @@
 	return err
 }
 
+// unstructuredTypeConverter gives the converter it wraps the unstructured form
+// of an object.  The deduced converter walks Go values by reflection and panics
+// on uint64, which the Envoy Gateway API uses (a rate limit's fixed cost, for
+// one).  The unstructured form holds int64, and a value that does not fit is
+// reported as an error.
+type unstructuredTypeConverter struct {
+	managedfields.TypeConverter
+}
+
+func (c unstructuredTypeConverter) ObjectToTyped(obj runtime.Object, opts ...typed.ValidationOptions) (*typed.TypedValue, error) {
+	content, err := runtime.DefaultUnstructuredConverter.ToUnstructured(obj)
+	if err != nil {
+		return nil, err
+	}
+	return c.TypeConverter.ObjectToTyped(&unstructured.Unstructured{Object: content}, opts...)
+}
+
 // newOfflineGatewayAPIClient returns an in-memory Kubernetes client that
 // understands Envoy-Gateway, Gateway-API resources and any extension-server
 // policy kinds supplied by an extension.
@@ -180,6 +209,11 @@
 
 	builder := fake.NewClientBuilder().
 		WithScheme(scheme).
+		// The client's own defaults, with the second one wrapped.
+		WithTypeConverters(
+			clientgoapplyconfigurations.NewTypeConverter(clientgoscheme.Scheme),
+			unstructuredTypeConverter{managedfields.NewDeducedTypeConverter()},
+		).
 		WithIndex(&gwapiv1.Gateway{}, classGatewayIndex, gatewayIndexFunc).
 		WithIndex(&gwapiv1.Gateway{}, secretGatewayIndex, secretGatewayIndexFunc).
 		WithIndex(&gwapiv1.ListenerSet{}, gatewayListenerSetIndex, gatewayListenerSetIndexFunc).
@@ -231,3 +265,32 @@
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
