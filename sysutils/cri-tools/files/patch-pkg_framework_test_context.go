--- pkg/framework/test_context.go
+++ pkg/framework/test_context.go
@@ -36,6 +36,7 @@
 type TestImageList struct {
 	DefaultTestContainerImage string `yaml:"defaultTestContainerImage"`
 	WebServerTestImage        string `yaml:"webServerTestImage"`
+	HostNetWebServerTestImage string `yaml:"hostNetWebServerTestImage"`
 }
 
 // BenchmarkingParamsType is the type of benchmarking-related params.
