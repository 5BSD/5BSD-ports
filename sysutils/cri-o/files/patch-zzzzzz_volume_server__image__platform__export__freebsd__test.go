--- server/image_platform_export_freebsd_test.go
+++ server/image_platform_export_freebsd_test.go
@@ -36,3 +36,7 @@
 func (s *Server) PullCandidatePolicyForTest(ctx context.Context, source *imageTypes.SystemContext, candidate storage.RegistryImageReference, required string) (storage.RegistryImageReference, error) {
 	return s.pullImageCandidate(ctx, source, candidate, nil, "", required)
 }
+
+func (s *Server) SetLifecycleCheckpointForTest(v bool) { s.config.SetCheckpointRestore(v) }
+func (s *Server) LifecycleCheckpointForTest() bool     { return s.config.CheckpointRestore() }
+func (s *Server) SetLifecyclePodEventsForTest(v bool)  { s.config.EnablePodEvents = v }
