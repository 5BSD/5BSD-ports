--- server/container_create.go
+++ server/container_create.go
@@ -409,6 +409,27 @@
 
 	log.Infof(ctx, "Creating container: %s", oci.LabelsToDescription(req.GetConfig().GetLabels()))
 
+	sb, err := s.getPodSandboxFromRequest(ctx, req.GetPodSandboxId())
+	if err != nil {
+		if errors.Is(err, sandbox.ErrIDEmpty) {
+			return nil, err
+		}
+
+		return nil, fmt.Errorf("specified sandbox not found: %s: %w", req.GetPodSandboxId(), err)
+	}
+
+	requiredImageOS, err := s.sandboxImagePolicy(sb)
+	if err != nil {
+		return nil, err
+	}
+	if requiredImageOS != "" {
+		for _, mount := range req.Config.Mounts {
+			if mount.GetImage() != nil {
+				return nil, fmt.Errorf("image volumes unsupported for required image platform")
+			}
+		}
+	}
+
 	// Check if image is a file. If it is a file it might be a checkpoint archive.
 	checkpointImage, err := func() (bool, error) {
 		if !s.config.CheckpointRestore() {
@@ -438,28 +459,8 @@
 		return nil, err
 	}
 
-	sb, err := s.getPodSandboxFromRequest(ctx, req.GetPodSandboxId())
-	if err != nil {
-		if errors.Is(err, sandbox.ErrIDEmpty) {
-			return nil, err
-		}
-
-		return nil, fmt.Errorf("specified sandbox not found: %s: %w", req.GetPodSandboxId(), err)
-	}
-
-	requiredImageOS, err := s.sandboxImagePolicy(sb)
-	if err != nil {
-		return nil, err
-	}
-	if requiredImageOS != "" {
-		if checkpointImage {
-			return nil, fmt.Errorf("checkpoint restore unsupported for required image platform")
-		}
-		for _, mount := range req.Config.Mounts {
-			if mount.GetImage() != nil {
-				return nil, fmt.Errorf("image volumes unsupported for required image platform")
-			}
-		}
+	if requiredImageOS != "" && checkpointImage {
+		return nil, fmt.Errorf("checkpoint restore unsupported for required image platform")
 	}
 	if checkpointImage {
 		// This might be a checkpoint image. Let's pass
