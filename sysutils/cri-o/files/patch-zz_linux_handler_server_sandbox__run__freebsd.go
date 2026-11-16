--- server/sandbox_run_freebsd.go.orig
+++ server/sandbox_run_freebsd.go
@@ -215,12 +215,6 @@
 		return nil, err
 	}
 
-	// add annotations
-	kubeAnnotationsJSON, err := json.Marshal(kubeAnnotations)
-	if err != nil {
-		return nil, err
-	}
-
 	nsOptsJSON, err := json.Marshal(securityContext.NamespaceOptions)
 	if err != nil {
 		return nil, err
@@ -273,7 +267,9 @@
 
 	g.AddAnnotation(annotations.Metadata, string(metadataJSON))
 	g.AddAnnotation(annotations.Labels, string(labelsJSON))
-	g.AddAnnotation(annotations.Annotations, string(kubeAnnotationsJSON))
+	if err := s.writeSandboxImagePolicy(g, kubeAnnotations, runtimeHandler); err != nil {
+		return nil, err
+	}
 	g.AddAnnotation(annotations.LogPath, logPath)
 	g.AddAnnotation(annotations.Name, sboxName)
 	g.AddAnnotation(annotations.SandboxName, sboxName)
@@ -285,7 +281,6 @@
 	g.AddAnnotation(annotations.ContainerName, containerName)
 	g.AddAnnotation(annotations.ContainerID, sboxId)
 	g.AddAnnotation(annotations.PrivilegedRuntime, fmt.Sprintf("%v", privileged))
-	g.AddAnnotation(annotations.RuntimeHandler, runtimeHandler)
 	g.AddAnnotation(annotations.ResolvPath, sbox.ResolvPath())
 	g.AddAnnotation(annotations.HostName, hostname)
 	g.AddAnnotation(annotations.NamespaceOptions, string(nsOptsJSON))
@@ -341,6 +336,7 @@
 	if err != nil {
 		return nil, err
 	}
+	sb.SetImagePolicyReceipt(g.Config.Annotations[imagePolicyReceipt])
 
 	if err := s.addSandbox(ctx, sb); err != nil {
 		return nil, err
