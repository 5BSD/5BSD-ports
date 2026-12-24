--- server/server.go.orig
+++ server/server.go
@@ -106,10 +106,13 @@
 // pullArguments are used to identify a pullOperation via an input image name and
 // possibly specified credentials.
 type pullArguments struct {
-	image         string
-	sandboxCgroup string
-	credentials   imageTypes.DockerAuthConfig
-	namespace     string
+	runtimeHandler  string
+	requiredImageOS string
+	policyReceipt   string
+	image           string
+	sandboxCgroup   string
+	credentials     imageTypes.DockerAuthConfig
+	namespace       string
 }
 
 // pullOperation is used to synchronize parallel pull operations via the
