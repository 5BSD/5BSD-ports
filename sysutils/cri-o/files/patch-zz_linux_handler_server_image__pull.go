--- server/image_pull.go.orig
+++ server/image_pull.go
@@ -43,7 +43,11 @@
 
 	log.Infof(ctx, "Pulling image: %s", image)
 
-	pullArgs := pullArguments{image: image}
+	required, receipt, err := s.config.RequiredImagePolicy(img.GetRuntimeHandler())
+	if err != nil {
+		return nil, err
+	}
+	pullArgs := pullArguments{image: image, runtimeHandler: img.GetRuntimeHandler(), requiredImageOS: required, policyReceipt: receipt}
 
 	sc := req.GetSandboxConfig()
 	if sc != nil {
@@ -123,6 +127,22 @@
 		return nil, storage.WrapSignatureCRIErrorIfNeeded(pullOp.err)
 	}
 
+	if required != "" {
+		currentOS, currentReceipt, err := s.config.RequiredImagePolicy(pullArgs.runtimeHandler)
+		if err != nil {
+			return nil, err
+		}
+		if currentOS != required || currentReceipt != receipt {
+			return nil, fmt.Errorf("image policy changed during pull")
+		}
+		image, err := s.storageImageStatus(ctx, &types.ImageSpec{Image: pullOp.imageRef, RuntimeHandler: pullArgs.runtimeHandler})
+		if err != nil {
+			return nil, err
+		}
+		if err := verifyRequiredImage(required, image); err != nil {
+			return nil, err
+		}
+	}
 	log.Infof(ctx, "Pulled image: %s", pullOp.imageRef)
 
 	return &types.PullImageResponse{
@@ -144,6 +164,8 @@
 	if err != nil {
 		return "", fmt.Errorf("get context for namespace: %w", err)
 	}
+
+	sourceCtx = *imagePlatformContext(&sourceCtx, pullArgs.requiredImageOS)
 
 	log.Debugf(ctx, "Using pull policy path for image %s: %q", pullArgs.image, sourceCtx.SignaturePolicyPath)
 
@@ -191,7 +213,7 @@
 	lastErr := errors.New("internal error: pullImage failed but reported no error reason")
 
 	for _, remoteCandidateName := range remoteCandidates {
-		imageRef, err := s.pullImageCandidate(ctx, &sourceCtx, remoteCandidateName, decryptConfig, cgroup)
+		imageRef, err := s.pullImageCandidate(ctx, &sourceCtx, remoteCandidateName, decryptConfig, cgroup, pullArgs.requiredImageOS)
 		if err == nil {
 			// Update metric for successful image pulls
 			metrics.Instance().MetricImagePullsSuccessesInc(remoteCandidateName)
@@ -297,7 +319,7 @@
 	return cleanup, nil
 }
 
-func (s *Server) pullImageCandidate(ctx context.Context, sourceCtx *imageTypes.SystemContext, remoteCandidateName storage.RegistryImageReference, decryptConfig *encconfig.DecryptConfig, cgroup string) (storage.RegistryImageReference, error) {
+func (s *Server) pullImageCandidate(ctx context.Context, sourceCtx *imageTypes.SystemContext, remoteCandidateName storage.RegistryImageReference, decryptConfig *encconfig.DecryptConfig, cgroup, requiredImageOS string) (storage.RegistryImageReference, error) {
 	// Collect pull progress metrics
 	progress := make(chan imageTypes.ProgressProperties)
 	defer close(progress)
@@ -312,7 +334,7 @@
 
 	repoDigest, err := s.ContainerServer.StorageImageServer().PullImage(pullCtx, remoteCandidateName, &storage.ImageCopyOptions{
 		SourceCtx:        sourceCtx,
-		DestinationCtx:   s.config.SystemContext,
+		DestinationCtx:   imagePlatformContext(s.config.SystemContext, requiredImageOS),
 		OciDecryptConfig: decryptConfig,
 		ProgressInterval: s.ContainerServer.Config().PullProgressTimeout / 10,
 		Progress:         progress,
