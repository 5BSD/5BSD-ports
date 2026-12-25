--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/common/proxy_sds.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/common/proxy_sds.go
@@ -5,7 +5,10 @@
 
 package common
 
-import "fmt"
+import (
+	"encoding/json"
+	"fmt"
+)
 
 // xDS certificate rotation is supported by using SDS path-based resource files.
 
@@ -15,9 +18,17 @@
 )
 
 func GetSdsCAConfigMapData(ca string) string {
+	return GetSdsCAConfigMapDataForServer(ca, "envoy-gateway")
+}
+
+// GetSdsCAConfigMapDataForServer binds xDS validation to the provider's server identity.
+func GetSdsCAConfigMapDataForServer(ca, serverName string) string {
+	// Marshaling strings cannot fail and preserves valid JSON for arbitrary paths.
+	caJSON, _ := json.Marshal(ca)
+	nameJSON, _ := json.Marshal(serverName)
 	return fmt.Sprintf(`{"resources":[{"@type":"type.googleapis.com/envoy.extensions.transport_sockets.tls.v3.Secret",`+
-		`"name":"xds_trusted_ca","validation_context":{"trusted_ca":{"filename":"%s"},`+
-		`"match_typed_subject_alt_names":[{"san_type":"DNS","matcher":{"exact":"envoy-gateway"}}]}}]}`, ca)
+		`"name":"xds_trusted_ca","validation_context":{"trusted_ca":{"filename":%s},`+
+		`"match_typed_subject_alt_names":[{"san_type":"DNS","matcher":{"exact":%s}}]}}]}`, caJSON, nameJSON)
 }
 
 func GetSdsCertConfigMapData(tlsCert, tlsKey string) string {
