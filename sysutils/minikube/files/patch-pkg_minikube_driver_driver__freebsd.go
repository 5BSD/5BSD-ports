--- pkg/minikube/driver/driver_freebsd.go.orig
+++ pkg/minikube/driver/driver_freebsd.go
@@ -18,9 +18,12 @@
 
 import "os/exec"
 
-// supportedDrivers is a list of supported drivers on Darwin.
+// supportedDrivers is a list of supported drivers on FreeBSD.
 var supportedDrivers = []string{
 	VirtualBox,
+	QEMU2,
+	QEMU,
+	SSH,
 }
 
 func VBoxManagePath() string {
