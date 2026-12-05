--- server/sandbox_run.go.orig
+++ server/sandbox_run.go
@@ -66,8 +66,12 @@
 
 // RunPodSandbox creates and runs a pod-level sandbox.
 func (s *Server) RunPodSandbox(ctx context.Context, req *types.RunPodSandboxRequest) (*types.RunPodSandboxResponse, error) {
-	// platform dependent call
-	return s.runPodSandbox(ctx, req)
+	bound, err := s.bindSandboxImagePolicy(req)
+	if err != nil {
+		return nil, err
+	}
+	// Native infrastructure pause image stays on the internal sandbox path.
+	return s.runPodSandbox(ctx, bound)
 }
 
 func convertPortMappings(in []*types.PortMapping) []*hostport.PortMapping {
