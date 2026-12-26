--- internal/infrastructure/host/proxy_exit_test.go.orig
+++ internal/infrastructure/host/proxy_exit_test.go
@@ -0,0 +1,52 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package host
+
+import (
+	"context"
+	"io"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+	func_e_api "github.com/tetratelabs/func-e/api"
+
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+)
+
+func TestRunEnvoyCleanExit(t *testing.T) {
+	cfg, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+
+	t.Run("an exit nobody asked for is a runner error", func(t *testing.T) {
+		infra := newMockInfra(t, cfg)
+		infra.envoyRunner = func(context.Context, []string, ...func_e_api.RunOption) error { return nil }
+
+		infra.runEnvoy(t.Context(), "", "proxy", nil)
+		value, ok := infra.proxyContextMap.Load("proxy")
+		require.True(t, ok)
+		pCtx := value.(*proxyContext)
+		defer pCtx.cancel()
+		<-pCtx.exit
+
+		reported, ok := infra.errors.RunnerErrors.Load(infra.errors.RunnerName)
+		require.True(t, ok)
+		require.ErrorContains(t, reported, "envoy exited without being stopped")
+	})
+
+	t.Run("a requested stop is not", func(t *testing.T) {
+		infra := newMockInfra(t, cfg)
+		infra.envoyRunner = func(ctx context.Context, _ []string, _ ...func_e_api.RunOption) error {
+			<-ctx.Done()
+			return nil
+		}
+
+		infra.runEnvoy(t.Context(), "", "proxy", nil)
+		infra.stopEnvoy("proxy")
+
+		_, ok := infra.errors.RunnerErrors.Load(infra.errors.RunnerName)
+		require.False(t, ok)
+	})
+}
