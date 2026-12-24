--- server/image_status.go.orig
+++ server/image_status.go
@@ -36,6 +36,13 @@
 	}
 
 	if status == nil {
+		required, _, policyErr := s.config.RequiredImagePolicy(img.GetRuntimeHandler())
+		if policyErr != nil {
+			return nil, policyErr
+		}
+		if required != "" {
+			return &types.ImageStatusResponse{}, nil
+		} // Artifacts have no workload ABI.
 		artifact, err := s.ArtifactStore().Status(ctx, img.GetImage())
 		if err == nil {
 			return &types.ImageStatusResponse{
@@ -95,8 +102,13 @@
 // storageImageStatus calls ImageStatus for a k8s ImageSpec.
 // Returns (nil, nil) if image was not found.
 func (s *Server) storageImageStatus(ctx context.Context, spec *types.ImageSpec) (*pkgstorage.ImageResult, error) {
+	required, _, err := s.config.RequiredImagePolicy(spec.GetRuntimeHandler())
+	if err != nil {
+		return nil, err
+	}
+	systemContext := imagePlatformContext(s.config.SystemContext, required)
 	if id := s.ContainerServer.StorageImageServer().HeuristicallyTryResolvingStringAsIDPrefix(spec.GetImage()); id != nil {
-		status, err := s.ContainerServer.StorageImageServer().ImageStatusByID(s.config.SystemContext, *id)
+		status, err := s.ContainerServer.StorageImageServer().ImageStatusByID(systemContext, *id)
 		if err != nil {
 			if errors.Is(err, istorage.ErrNoSuchImage) || errors.Is(err, storage.ErrImageUnknown) {
 				log.Infof(ctx, "Image %s not found", spec.GetImage())
@@ -109,10 +121,13 @@
 			return nil, err
 		}
 
+		if verifyRequiredImage(required, status) != nil {
+			return nil, nil
+		} // A wrong-platform cached image is not usable.
 		return status, nil
 	}
 
-	potentialMatches, err := s.ContainerServer.StorageImageServer().CandidatesForPotentiallyShortImageName(s.config.SystemContext, spec.GetImage())
+	potentialMatches, err := s.ContainerServer.StorageImageServer().CandidatesForPotentiallyShortImageName(systemContext, spec.GetImage())
 	if err != nil {
 		if len(spec.GetImage()) >= 3 && isHexString(spec.GetImage()) {
 			log.Debugf(ctx, "CandidatesForPotentiallyShortImageName failed for %q, but input looks like digest/ID: %v", spec.GetImage(), err)
@@ -126,7 +141,7 @@
 	var lastErr error
 
 	for _, name := range potentialMatches {
-		status, err := s.ContainerServer.StorageImageServer().ImageStatusByName(s.config.SystemContext, name)
+		status, err := s.ContainerServer.StorageImageServer().ImageStatusByName(systemContext, name)
 		if err != nil {
 			if errors.Is(err, istorage.ErrNoSuchImage) {
 				log.Debugf(ctx, "Can't find %s", name)
@@ -140,6 +155,9 @@
 			continue
 		}
 
+		if verifyRequiredImage(required, status) != nil {
+			return nil, nil
+		} // A wrong-platform cached image is not usable.
 		return status, nil
 	}
 
