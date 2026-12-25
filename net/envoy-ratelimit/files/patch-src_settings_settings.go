--- src/settings/settings.go.orig
+++ src/settings/settings.go
@@ -20,6 +20,10 @@
 	Port      int    `envconfig:"PORT" default:"8080"`
 	DebugHost string `envconfig:"DEBUG_HOST" default:"0.0.0.0"`
 	DebugPort int    `envconfig:"DEBUG_PORT" default:"6070"`
+	// DebugEnabled says whether the debug listener at DebugHost:DebugPort is
+	// opened.  It serves profiles, the loaded configuration and the statistics
+	// without authentication.
+	DebugEnabled bool `envconfig:"DEBUG_ENABLED" default:"true"`
 
 	// GRPC server settings
 	// If GrpcUds is set we'll listen on the specified unix domain socket address
