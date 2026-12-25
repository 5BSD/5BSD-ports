--- vendor/github.com/envoyproxy/gateway/cmd/envoy-gateway/root/runner_exit_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/cmd/envoy-gateway/root/runner_exit_test.go
@@ -0,0 +1,73 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package root
+
+import (
+	"context"
+	"errors"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+)
+
+func TestWithFatalRunnerErrors(t *testing.T) {
+	infrastructure := string(egv1a1.LogComponentInfrastructureRunner)
+	failure := errors.New("start host rate-limit service: no such file or directory")
+
+	t.Run("infrastructure runner error ends the context", func(t *testing.T) {
+		ctx, handler := WithFatalRunnerErrors(t.Context())
+		require.NoError(t, FatalRunnerError(ctx))
+
+		handler(infrastructure, failure)
+
+		// The handler ends the context before it returns.
+		require.ErrorIs(t, ctx.Err(), context.Canceled)
+		err := FatalRunnerError(ctx)
+		require.ErrorIs(t, err, failure)
+		var runnerErr *RunnerError
+		require.ErrorAs(t, err, &runnerErr)
+		require.Equal(t, infrastructure, runnerErr.Runner)
+		require.Equal(t, infrastructure+" runner: "+failure.Error(), err.Error())
+	})
+
+	t.Run("first error is kept", func(t *testing.T) {
+		ctx, handler := WithFatalRunnerErrors(t.Context())
+
+		handler(infrastructure, failure)
+		handler(infrastructure, errors.New("later"))
+
+		require.ErrorIs(t, FatalRunnerError(ctx), failure)
+	})
+
+	t.Run("other runners do not end the context", func(t *testing.T) {
+		ctx, handler := WithFatalRunnerErrors(t.Context())
+
+		for _, runner := range []string{
+			string(egv1a1.LogComponentProviderRunner),
+			string(egv1a1.LogComponentGatewayAPIRunner),
+			string(egv1a1.LogComponentXdsTranslatorRunner),
+			"unknown",
+		} {
+			handler(runner, failure)
+		}
+
+		require.NoError(t, ctx.Err())
+		require.NoError(t, FatalRunnerError(ctx))
+	})
+
+	t.Run("error during a shutdown is not recorded", func(t *testing.T) {
+		parent, stop := context.WithCancel(t.Context())
+		ctx, handler := WithFatalRunnerErrors(parent)
+
+		stop()
+		<-ctx.Done()
+		handler(infrastructure, failure)
+
+		require.NoError(t, FatalRunnerError(ctx))
+	})
+}
