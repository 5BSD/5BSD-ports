--- pkg/validate/consts.go
+++ pkg/validate/consts.go
@@ -259,6 +259,10 @@
 	if framework.TestContext.TestImageList.WebServerTestImage != "" {
 		webServerImage = framework.TestContext.TestImageList.WebServerTestImage
 	}
+
+	if framework.TestContext.TestImageList.HostNetWebServerTestImage != "" {
+		hostNetWebServerImage = framework.TestContext.TestImageList.HostNetWebServerTestImage
+	}
 })
 
 // Streaming test constants
