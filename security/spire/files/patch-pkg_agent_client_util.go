--- pkg/agent/client/util.go.orig
+++ pkg/agent/client/util.go
@@ -32,6 +32,7 @@ func additionalAttributesFromProto(in *types.Entry_Add
 	if in != nil {
 		return &common.RegistrationEntry_AdditionalAttributes{
 			DisableX509SvidPrefetch: in.DisableX509SvidPrefetch,
+			JwtSvidIncludeJti:       in.JwtSvidIncludeJti,
 		}
 	}
 	return nil
