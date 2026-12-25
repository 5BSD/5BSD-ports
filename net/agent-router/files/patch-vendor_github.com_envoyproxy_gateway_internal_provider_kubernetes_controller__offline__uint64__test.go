--- /dev/null
+++ vendor/github.com/envoyproxy/gateway/internal/provider/kubernetes/controller_offline_uint64_test.go
@@ -0,0 +1,64 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package kubernetes
+
+import (
+	"context"
+	"math"
+	"testing"
+
+	"github.com/stretchr/testify/require"
+	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
+	"sigs.k8s.io/controller-runtime/pkg/client"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+)
+
+func costPolicy(cost uint64) *egv1a1.BackendTrafficPolicy {
+	return &egv1a1.BackendTrafficPolicy{
+		TypeMeta:   metav1.TypeMeta{APIVersion: egv1a1.GroupVersion.String(), Kind: egv1a1.KindBackendTrafficPolicy},
+		ObjectMeta: metav1.ObjectMeta{Namespace: "default", Name: "budget"},
+		Spec: egv1a1.BackendTrafficPolicySpec{
+			RateLimit: &egv1a1.RateLimitSpec{
+				Global: &egv1a1.GlobalRateLimit{
+					Rules: []egv1a1.RateLimitRule{{
+						Limit: egv1a1.RateLimitValue{Requests: 25, Unit: egv1a1.RateLimitUnitDay},
+						Cost: &egv1a1.RateLimitCost{
+							Request: &egv1a1.RateLimitCostSpecifier{From: egv1a1.RateLimitCostFromNumber, Number: &cost},
+						},
+					}},
+				},
+			},
+		},
+	}
+}
+
+// The offline client stores objects with uint64 fields, the way the file
+// provider writes them: create, then merge patch.
+func TestOfflineClientStoresUint64(t *testing.T) {
+	ctx := context.Background()
+	c := newOfflineGatewayAPIClient(nil, false)
+	stored := func() uint64 {
+		got := &egv1a1.BackendTrafficPolicy{}
+		require.NoError(t, c.Get(ctx, client.ObjectKey{Namespace: "default", Name: "budget"}, got))
+		return *got.Spec.RateLimit.Global.Rules[0].Cost.Request.Number
+	}
+
+	require.NoError(t, c.Create(ctx, costPolicy(0)))
+	require.Equal(t, uint64(0), stored())
+	require.NoError(t, c.Patch(ctx, costPolicy(7), client.Merge))
+	require.Equal(t, uint64(7), stored())
+	require.NoError(t, c.Patch(ctx, costPolicy(math.MaxInt64), client.Merge))
+	require.Equal(t, uint64(math.MaxInt64), stored())
+}
+
+// A value the store cannot hold is an error, not a panic.
+func TestOfflineClientRefusesUint64Overflow(t *testing.T) {
+	c := newOfflineGatewayAPIClient(nil, false)
+	require.NotPanics(t, func() {
+		require.Error(t, c.Create(context.Background(), costPolicy(math.MaxUint64)))
+	})
+}
