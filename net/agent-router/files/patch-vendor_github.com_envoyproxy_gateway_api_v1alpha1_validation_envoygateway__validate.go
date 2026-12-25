--- vendor/github.com/envoyproxy/gateway/api/v1alpha1/validation/envoygateway_validate.go.orig
+++ vendor/github.com/envoyproxy/gateway/api/v1alpha1/validation/envoygateway_validate.go
@@ -7,6 +7,7 @@
 
 import (
 	"fmt"
+	"net/netip"
 	"net/url"
 	"slices"
 	"strings"
@@ -261,6 +262,10 @@
 		return fmt.Errorf("ratelimit redis url is empty")
 	}
 	for _, host := range strings.Split(redisURL, ",") {
+		// Match Gateway 1.10.1: numeric IP:port is a Redis endpoint, not a URL scheme.
+		if ap, err := netip.ParseAddrPort(host); err == nil && ap.Port() != 0 {
+			continue
+		}
 		if _, err := url.Parse(host); err != nil {
 			return fmt.Errorf("unknown ratelimit redis url format: %w", err)
 		}
