--- vendor/github.com/envoyproxy/gateway/internal/xds/translator/translator.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/xds/translator/translator.go
@@ -201,6 +201,10 @@
 	// ServiceURL is the URL of the global
 	// rate limit service.
 	ServiceURL string
+
+	// Host mode uses its private certificate directory and localhost identity.
+	ClientCACertPath string
+	ServerName       string
 
 	// Timeout specifies the timeout period for the proxy to access the ratelimit server
 	// If not set, timeout is 20000000(20ms).
