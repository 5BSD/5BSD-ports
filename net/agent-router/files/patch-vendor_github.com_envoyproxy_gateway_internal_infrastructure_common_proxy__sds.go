--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/common/proxy_sds.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/common/proxy_sds.go
@@ -5,7 +5,10 @@
 
 package common
 
-import "fmt"
+import (
+	"fmt"
+	"strings"
+)
 
 // xDS certificate rotation is supported by using SDS path-based resource files.
 
@@ -14,10 +17,16 @@
 	SdsCertFilename = "xds-certificate.json"
 )
 
-func GetSdsCAConfigMapData(ca string) string {
+// GetSdsCAConfigMapData returns the SDS resource the proxies verify the xDS server with. The server's
+// certificate must have the DNS name envoy-gateway or one of otherNames.
+func GetSdsCAConfigMapData(ca string, otherNames ...string) string {
+	var others strings.Builder
+	for _, name := range otherNames {
+		fmt.Fprintf(&others, `,{"san_type":"DNS","matcher":{"exact":"%s"}}`, name)
+	}
 	return fmt.Sprintf(`{"resources":[{"@type":"type.googleapis.com/envoy.extensions.transport_sockets.tls.v3.Secret",`+
 		`"name":"xds_trusted_ca","validation_context":{"trusted_ca":{"filename":"%s"},`+
-		`"match_typed_subject_alt_names":[{"san_type":"DNS","matcher":{"exact":"envoy-gateway"}}]}}]}`, ca)
+		`"match_typed_subject_alt_names":[{"san_type":"DNS","matcher":{"exact":"envoy-gateway"}}%s]}}]}`, ca, others.String())
 }
 
 func GetSdsCertConfigMapData(tlsCert, tlsKey string) string {
