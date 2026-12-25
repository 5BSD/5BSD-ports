--- /dev/null
+++ pkg/agent/client/util_test.go
@@ -0,0 +1,41 @@
+package client
+
+import (
+	"testing"
+
+	"github.com/spiffe/spire-api-sdk/proto/spire/api/types"
+	"github.com/spiffe/spire/proto/spire/common"
+	"github.com/spiffe/spire/test/spiretest"
+	"github.com/stretchr/testify/require"
+)
+
+func TestSlicedEntryFromProtoAdditionalAttributes(t *testing.T) {
+	for _, tt := range []struct {
+		name   string
+		attrs  *types.Entry_AdditionalAttributes
+		expect *common.RegistrationEntry_AdditionalAttributes
+	}{
+		{name: "none"},
+		{
+			name:   "disable X509-SVID prefetch",
+			attrs:  &types.Entry_AdditionalAttributes{DisableX509SvidPrefetch: true},
+			expect: &common.RegistrationEntry_AdditionalAttributes{DisableX509SvidPrefetch: true},
+		},
+		{
+			name:   "include JTI",
+			attrs:  &types.Entry_AdditionalAttributes{JwtSvidIncludeJti: true},
+			expect: &common.RegistrationEntry_AdditionalAttributes{JwtSvidIncludeJti: true},
+		},
+	} {
+		t.Run(tt.name, func(t *testing.T) {
+			entry, err := slicedEntryFromProto(&types.Entry{
+				Id:                   "ID",
+				SpiffeId:             &types.SPIFFEID{TrustDomain: "example.org", Path: "/workload"},
+				Selectors:            []*types.Selector{{Type: "unix", Value: "uid:1000"}},
+				AdditionalAttributes: tt.attrs,
+			})
+			require.NoError(t, err)
+			spiretest.RequireProtoEqual(t, tt.expect, entry.AdditionalAttributes)
+		})
+	}
+}
