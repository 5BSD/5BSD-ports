--- internal/lib/container_server.go.orig
+++ internal/lib/container_server.go
@@ -331,6 +331,7 @@
 	if err != nil {
 		return nil, err
 	}
+	sb.SetImagePolicyReceipt(m.Annotations[sandbox.ImagePolicyReceiptAnnotation])
 
 	defer func() {
 		if retErr != nil {
