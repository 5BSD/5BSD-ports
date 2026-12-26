--- vendor/github.com/envoyproxy/gateway/internal/provider/file/panic_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/provider/file/panic_test.go
@@ -0,0 +1,70 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package file
+
+import (
+	"context"
+	"io"
+	"os"
+	"path/filepath"
+	"testing"
+	"time"
+
+	"github.com/stretchr/testify/require"
+	"sigs.k8s.io/controller-runtime/pkg/client"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/message"
+)
+
+type panickingClient struct{ client.Client }
+
+func (panickingClient) Get(context.Context, client.ObjectKey, client.Object, ...client.GetOption) error {
+	panic("store failed")
+}
+
+// A panic while the resources load leaves Start instead of waiting for workers
+// that only the caller's context, still live, would end.
+func TestStartDoesNotHidePanic(t *testing.T) {
+	dir := t.TempDir()
+	require.NoError(t, os.WriteFile(filepath.Join(dir, "class.yaml"), []byte(`apiVersion: gateway.networking.k8s.io/v1
+kind: GatewayClass
+metadata:
+  name: test
+spec:
+  controllerName: gateway.envoyproxy.io/gatewayclass-controller
+`), 0o600))
+	server, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+	server.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{
+		Type: egv1a1.ProviderTypeCustom,
+		Custom: &egv1a1.EnvoyGatewayCustomProvider{
+			Resource: egv1a1.EnvoyGatewayResourceProvider{
+				Type: egv1a1.ResourceProviderTypeFile,
+				File: &egv1a1.EnvoyGatewayFileResourceProvider{Paths: []string{dir}},
+			},
+		},
+	}
+	ctx, cancel := context.WithCancel(context.Background())
+	defer cancel()
+	p, err := New(ctx, server, new(message.ProviderResources), message.RunnerErrorNotifier{RunnerName: t.Name(), RunnerErrors: new(message.RunnerErrors)})
+	require.NoError(t, err)
+	p.healthAddress = "127.0.0.1:0"
+	p.store.client = panickingClient{p.store.client}
+
+	left := make(chan any, 1)
+	go func() {
+		defer func() { left <- recover() }()
+		_ = p.Start(ctx)
+	}()
+	select {
+	case got := <-left:
+		require.Equal(t, "store failed", got)
+	case <-time.After(20 * time.Second):
+		require.FailNow(t, "Start is still waiting after a panic")
+	}
+}
