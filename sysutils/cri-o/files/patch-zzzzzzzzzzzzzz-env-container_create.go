--- server/container_create.go
+++ server/container_create.go
@@ -1131,17 +1131,23 @@
 	return nil
 }
 
+func addImageAndCRIEnv(specgen *generate.Generator, imageConfig *v1.Image, kubeEnvs []*types.KeyValue) {
+	for _, e := range mergeEnvs(imageConfig, kubeEnvs) {
+		key, value, ok := strings.Cut(e, "=")
+		if !ok || key == "" {
+			continue
+		}
+		specgen.AddProcessEnv(key, value)
+	}
+}
+
 func (s *Server) setupContainerEnvironmentAndWorkdir(ctx context.Context, specgen *generate.Generator, containerConfig *types.ContainerConfig, containerImageConfig *v1.Image, containerInfo *storage.ContainerInfo, mountPoint, mountLabel string, linux *types.LinuxContainerConfig, securityContext *types.LinuxContainerSecurityContext) ([]rspec.Mount, error) {
 	// First add any configured environment variables from crio config.
 	// They will get overridden if specified in the image or container config.
 	specgen.AddMultipleProcessEnv(s.ContainerServer.Config().DefaultEnv)
 
 	// Add environment variables from image the CRI configuration
-	envs := mergeEnvs(containerImageConfig, containerConfig.GetEnvs())
-	for _, e := range envs {
-		parts := strings.SplitN(e, "=", 2)
-		specgen.AddProcessEnv(parts[0], parts[1])
-	}
+	addImageAndCRIEnv(specgen, containerImageConfig, containerConfig.GetEnvs())
 
 	// Setup user and groups
 	if linux != nil {
