--- internal/lib/sandbox/sandbox.go.orig
+++ internal/lib/sandbox/sandbox.go
@@ -37,22 +37,23 @@
 	// OCI pod name (eg "<namespace>-<name>-<attempt>")
 	name string
 	// Kubernetes pod name (eg, "<name>")
-	kubeName       string
-	logDir         string
-	containers     memorystore.Storer[*oci.Container]
-	createdAt      time.Time
-	processLabel   string
-	mountLabel     string
-	netns          nsmgr.Namespace
-	ipcns          nsmgr.Namespace
-	utsns          nsmgr.Namespace
-	userns         nsmgr.Namespace
-	shmPath        string
-	cgroupParent   string
-	runtimeHandler string
-	resolvPath     string
-	hostnamePath   string
-	hostname       string
+	kubeName           string
+	logDir             string
+	containers         memorystore.Storer[*oci.Container]
+	createdAt          time.Time
+	processLabel       string
+	mountLabel         string
+	netns              nsmgr.Namespace
+	ipcns              nsmgr.Namespace
+	utsns              nsmgr.Namespace
+	userns             nsmgr.Namespace
+	shmPath            string
+	cgroupParent       string
+	runtimeHandler     string
+	imagePolicyReceipt string
+	resolvPath         string
+	hostnamePath       string
+	hostname           string
 	// ipv4 or ipv6 cache
 	ips                []string
 	seccompProfilePath string
@@ -509,3 +510,13 @@
 
 	return s.created && !s.stopped
 }
+
+// ImagePolicyReceiptAnnotation is daemon-owned OCI persistence metadata, never
+// caller-visible PodSandboxConfig annotations.
+const ImagePolicyReceiptAnnotation = "io.5bsd.crio.image-policy-receipt"
+
+func (s *Sandbox) ImagePolicyReceipt() string { return s.imagePolicyReceipt }
+
+// SetImagePolicyReceipt is used only during construction or restoration before
+// publishing the sandbox. It is not an update API.
+func (s *Sandbox) SetImagePolicyReceipt(receipt string) { s.imagePolicyReceipt = receipt }
