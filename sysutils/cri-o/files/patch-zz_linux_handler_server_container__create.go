--- server/container_create.go.orig
+++ server/container_create.go
@@ -447,6 +447,20 @@
 		return nil, fmt.Errorf("specified sandbox not found: %s: %w", req.GetPodSandboxId(), err)
 	}
 
+	requiredImageOS, err := s.sandboxImagePolicy(sb)
+	if err != nil {
+		return nil, err
+	}
+	if requiredImageOS != "" {
+		if checkpointImage {
+			return nil, fmt.Errorf("checkpoint restore unsupported for required image platform")
+		}
+		for _, mount := range req.Config.Mounts {
+			if mount.GetImage() != nil {
+				return nil, fmt.Errorf("image volumes unsupported for required image platform")
+			}
+		}
+	}
 	if checkpointImage {
 		// This might be a checkpoint image. Let's pass
 		// it to the checkpoint code.
@@ -1283,6 +1297,11 @@
 // resolveAndVerifyContainerImage resolves the user-requested image reference to a concrete image,
 // verifies its signature policy, and returns detailed image metadata including image ID, names, and digests.
 func (s *Server) resolveAndVerifyContainerImage(ctx context.Context, ctr container.Container, sb *sandbox.Sandbox) (*containerImageResult, error) {
+	required, err := s.sandboxImagePolicy(sb)
+	if err != nil {
+		return nil, err
+	}
+	systemContext := imagePlatformContext(s.config.SystemContext, required)
 	userRequestedImage, err := ctr.UserRequestedImage()
 	if err != nil {
 		return nil, err
@@ -1290,19 +1309,19 @@
 
 	var imgResult *storage.ImageResult
 	if id := s.ContainerServer.StorageImageServer().HeuristicallyTryResolvingStringAsIDPrefix(userRequestedImage); id != nil {
-		imgResult, err = s.ContainerServer.StorageImageServer().ImageStatusByID(s.config.SystemContext, *id)
+		imgResult, err = s.ContainerServer.StorageImageServer().ImageStatusByID(systemContext, *id)
 		if err != nil {
 			return nil, err
 		}
 	} else {
-		potentialMatches, err := s.ContainerServer.StorageImageServer().CandidatesForPotentiallyShortImageName(s.config.SystemContext, userRequestedImage)
+		potentialMatches, err := s.ContainerServer.StorageImageServer().CandidatesForPotentiallyShortImageName(systemContext, userRequestedImage)
 		if err != nil {
 			return nil, err
 		}
 
 		var imgResultErr error
 		for _, name := range potentialMatches {
-			imgResult, imgResultErr = s.ContainerServer.StorageImageServer().ImageStatusByName(s.config.SystemContext, name)
+			imgResult, imgResultErr = s.ContainerServer.StorageImageServer().ImageStatusByName(systemContext, name)
 			if imgResultErr == nil {
 				break
 			}
@@ -1311,6 +1330,10 @@
 		if imgResultErr != nil {
 			return nil, imgResultErr
 		}
+	}
+
+	if err := verifyRequiredImage(required, imgResult); err != nil {
+		return nil, err
 	}
 
 	if userRequestedImage == "" {
