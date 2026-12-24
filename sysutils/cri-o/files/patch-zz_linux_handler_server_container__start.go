--- server/container_start.go.orig
+++ server/container_start.go
@@ -24,6 +24,10 @@
 	c, err := s.GetContainerFromShortID(ctx, req.GetContainerId())
 	if err != nil {
 		return nil, status.Errorf(codes.NotFound, "could not find container %q: %v", req.GetContainerId(), err)
+	}
+
+	if err := s.verifyContainerImagePolicy(ctx, c); err != nil {
+		return nil, err
 	}
 
 	if c.Restore() {
