--- server/container_update_resources.go.orig
+++ server/container_update_resources.go
@@ -30,6 +30,10 @@
 		return nil, fmt.Errorf("container %s is not running or created state: %s", c.ID(), state.Status)
 	}
 
+	if err := validatePlatformResourceUpdateWith(req.GetLinux(), req.GetWindows(), s.rdomCaps(ctx, c.Sandbox())); err != nil {
+		return nil, err
+	}
+
 	if req.GetLinux() != nil {
 		if err := reapplySharedCPUs(c, req); err != nil {
 			return nil, err
@@ -44,18 +48,20 @@
 			updated = req.GetLinux()
 		}
 
+		// NRI may replace the request; validate its result before conversion too.
+		if err := validatePlatformResourceUpdateWith(updated, nil, s.rdomCaps(ctx, c.Sandbox())); err != nil {
+			return nil, err
+		}
+
 		// Validate memory update before applying it.
 		if err := s.validateMemoryUpdate(ctx, c, updated.GetMemoryLimitInBytes()); err != nil {
 			return nil, fmt.Errorf("memory validation failed: %w", err)
 		}
 
 		resources := toOCIResources(updated)
-		if err := s.ContainerServer.Runtime().UpdateContainer(ctx, c, resources); err != nil {
+		if err := s.updateContainerResourceState(ctx, c, resources); err != nil {
 			return nil, err
 		}
-
-		// update memory store with updated resources
-		s.UpdateContainerLinuxResources(c, resources)
 
 		if err := s.nri.postUpdateContainer(ctx, c); err != nil {
 			log.Errorf(ctx, "NRI container post-update failed: %v", err)
