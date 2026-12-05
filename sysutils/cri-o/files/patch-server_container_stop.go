--- server/container_stop.go.orig
+++ server/container_stop.go
@@ -68,6 +68,9 @@
 }
 
 func (s *Server) postStopCleanup(ctx context.Context, ctr *oci.Container, sb *sandbox.Sandbox, hooks runtimehandlerhooks.RuntimeHandlerHooks) {
+	if err := s.cleanupStoppedPlatformTask(ctx, ctr, sb); err != nil {
+		log.Errorf(ctx, "Failed to release stopped task %s: %v", ctr.ID(), err)
+	}
 	if err := s.ContainerServer.StorageRuntimeServer().StopContainer(ctx, ctr.ID()); err != nil {
 		log.Errorf(ctx, "Failed to unmount container %s: %v", ctr.ID(), err)
 	}
