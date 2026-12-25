--- internal/extensionserver/extensionserver.go.orig
+++ internal/extensionserver/extensionserver.go
@@ -43,6 +43,9 @@
 	quotaRateLimitTimeout int64
 	// quotaRateLimitFailureModeDeny sets the failure mode for the rate limit filter.
 	quotaRateLimitFailureModeDeny bool
+	// standaloneListenerAddress is the IP address the Gateway listeners bind to in stand-alone mode.
+	// Empty keeps the address Envoy Gateway sets (all interfaces). See SetStandaloneListenerAddress.
+	standaloneListenerAddress string
 }
 
 const serverName = "envoy-gateway-extension-server"
