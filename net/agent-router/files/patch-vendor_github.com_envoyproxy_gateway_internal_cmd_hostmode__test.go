--- vendor/github.com/envoyproxy/gateway/internal/cmd/hostmode_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/cmd/hostmode_test.go
@@ -0,0 +1,56 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package cmd
+
+import (
+	"io"
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+)
+
+// Only a configuration with the host infrastructure provider reads the
+// host-mode variables.
+func TestGetConfigByPathHostSettings(t *testing.T) {
+	write := func(provider string) string {
+		path := filepath.Join(t.TempDir(), "envoy-gateway.yaml")
+		require.NoError(t, os.WriteFile(path, []byte(`apiVersion: gateway.envoyproxy.io/v1alpha1
+kind: EnvoyGateway
+gateway:
+  controllerName: gateway.envoyproxy.io/gatewayclass-controller
+provider:
+`+provider), 0o600))
+		return path
+	}
+	kubernetes := write("  type: Kubernetes\n")
+	host := write(`  type: Custom
+  custom:
+    resource:
+      type: File
+      file:
+        paths: ["/nonexistent"]
+    infrastructure:
+      type: Host
+      host: {}
+`)
+
+	t.Setenv(config.HostHealthPortEnv, "28003")
+	cfg, err := getConfigByPath(io.Discard, io.Discard, host)
+	require.NoError(t, err)
+	require.Equal(t, 28003, cfg.HostSettings().HealthPort)
+
+	t.Setenv(config.HostHealthPortEnv, "not-a-port")
+	_, err = getConfigByPath(io.Discard, io.Discard, host)
+	require.ErrorContains(t, err, config.HostHealthPortEnv)
+	for _, path := range []string{kubernetes, ""} {
+		_, err = getConfigByPath(io.Discard, io.Discard, path)
+		require.NoError(t, err)
+	}
+}
