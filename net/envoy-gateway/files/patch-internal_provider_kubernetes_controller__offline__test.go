--- internal/provider/kubernetes/controller_offline_test.go.orig
+++ internal/provider/kubernetes/controller_offline_test.go
@@ -14,6 +14,7 @@
 	"github.com/stretchr/testify/require"
 	corev1 "k8s.io/api/core/v1"
 	discoveryv1 "k8s.io/api/discovery/v1"
+	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
 	"k8s.io/apimachinery/pkg/runtime/schema"
 	"k8s.io/apimachinery/pkg/types"
 	client "sigs.k8s.io/controller-runtime/pkg/client"
@@ -386,3 +387,47 @@
 		})
 	}
 }
+
+// TestOfflineClientUint64Fields guards against the fake client's managed-fields
+// tracker panicking with "unsupported type: uint64" on API fields such as
+// ConsistentHash.TableSize, which hung standalone mode.
+func TestOfflineClientUint64Fields(t *testing.T) {
+	cli := newOfflineGatewayAPIClient(nil, false)
+	ctx := context.Background()
+
+	btp := &egv1a1.BackendTrafficPolicy{
+		TypeMeta: metav1.TypeMeta{
+			APIVersion: egv1a1.GroupVersion.String(),
+			Kind:       egv1a1.KindBackendTrafficPolicy,
+		},
+		ObjectMeta: metav1.ObjectMeta{
+			Name:      "consistent-hash",
+			Namespace: "default",
+		},
+		Spec: egv1a1.BackendTrafficPolicySpec{
+			LoadBalancer: &egv1a1.LoadBalancer{
+				Type: egv1a1.ConsistentHashLoadBalancerType,
+				ConsistentHash: &egv1a1.ConsistentHash{
+					Type:      egv1a1.SourceIPConsistentHashType,
+					TableSize: new(uint64(65537)),
+				},
+			},
+		},
+	}
+
+	require.NotPanics(t, func() {
+		require.NoError(t, cli.Create(ctx, btp.DeepCopy()))
+	})
+
+	got := &egv1a1.BackendTrafficPolicy{}
+	require.NoError(t, cli.Get(ctx, client.ObjectKeyFromObject(btp), got))
+	require.Equal(t, uint64(65537), *got.Spec.LoadBalancer.ConsistentHash.TableSize)
+
+	updated := btp.DeepCopy()
+	updated.Spec.LoadBalancer.ConsistentHash.TableSize = new(uint64(131071))
+	require.NotPanics(t, func() {
+		require.NoError(t, cli.Patch(ctx, updated, client.Merge))
+	})
+	require.NoError(t, cli.Get(ctx, client.ObjectKeyFromObject(btp), got))
+	require.Equal(t, uint64(131071), *got.Spec.LoadBalancer.ConsistentHash.TableSize)
+}
